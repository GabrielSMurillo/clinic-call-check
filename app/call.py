"""One phone call through a LiveKit room: caller on one side, agent on the other."""

import argparse
import asyncio
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from livekit import api, rtc

from app import traces
from app.agent import Receptionist, Strategy, build_session
from app.audio import LINE_RATE, phone_line, room_noise, speak, write_stereo
from app.caller import OPENING, SAME, Caller, patients
from app.clinic import Clinic, Visit, differences, plain
from app.drugs import DRUG_LIST, TEST_DRUGS
from app.hearing import Ear
from app.sound import likeness

ROOT = Path(__file__).parent.parent
WHISPER = ROOT / ".models" / "whisper-small"
VOICES = ("ef_dora", "em_alex")  # the patients
AGENT_VOICE = "em_santa"
URL, KEY, SECRET = "ws://127.0.0.1:7880", "devkey", "secret"  # `livekit-server --dev` defaults
FRAME = LINE_RATE // 50  # 20 ms
LOUD = 250
QUIET_S = 1.2  # the caller answers after this much silence
PATIENCE_S = 8  # and repeats the line when the agent says nothing for this long


def code_version() -> str:
    """Changes when the code that a call depends on changes, so results are never mixed."""
    names = ("agent", "audio", "call", "caller", "clinic", "drugs", "hearing", "letters", "sound")
    code = b"".join((ROOT / "app" / f"{name}.py").read_bytes() for name in names)
    return hashlib.sha256(code).hexdigest()[:8]


def token(identity: str, room: str) -> str:
    grants = api.VideoGrants(room_join=True, room=room)
    return api.AccessToken(KEY, SECRET).with_identity(identity).with_grants(grants).to_jwt()


@dataclass
class Phone:
    """The caller's handset: plays lines, records both sides and times the answers."""

    room: rtc.Room
    room_sound: np.ndarray | None = None  # noise for the whole call, repeated if it ends
    source: rtc.AudioSource = field(default_factory=lambda: rtc.AudioSource(LINE_RATE, 1))
    sent: list[np.ndarray] = field(default_factory=list)
    heard: list[np.ndarray] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    last_loud: float = 0
    new: int = 0  # how many heard frames the patient already listened to
    line_ended: float | None = None
    delays: list[float] = field(default_factory=list)
    tasks: set[asyncio.Task] = field(default_factory=set)

    def _keep(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def connect(self, name: str) -> None:
        self.room.on("track_subscribed", lambda track, *_: self._keep(self._listen(track)))
        self.room.register_text_stream_handler(
            "lk.transcription", lambda reader, who: self._keep(self._read(reader, who))
        )
        await self.room.connect(URL, token("caller", name))
        track = rtc.LocalAudioTrack.create_audio_track("phone", self.source)
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self.room.local_participant.publish_track(track, options)

    async def _read(self, reader, who: str) -> None:
        text = await reader.read_all()
        # The agent also publishes what it understood from the caller, labelled with their track.
        about = (reader.info.attributes or {}).get("lk.transcribed_track_id")
        own = {p.sid for p in self.room.local_participant.track_publications.values()}
        if who == "agent" and about not in own:
            self.texts.append(text)

    async def _listen(self, track) -> None:
        async for event in rtc.AudioStream(track, sample_rate=LINE_RATE, num_channels=1):
            pcm = np.frombuffer(event.frame.data, dtype=np.int16).copy()
            self.heard.append(pcm)
            if np.abs(pcm).max(initial=0) > LOUD:
                self.last_loud = time.monotonic()
                if self.line_ended:
                    self.delays.append(self.last_loud - self.line_ended)
                    self.line_ended = None

    async def _send(self, pcm: np.ndarray) -> None:
        for start in range(0, pcm.size, FRAME):
            chunk = np.zeros(FRAME, dtype=np.int16)
            part = pcm[start : start + FRAME]
            chunk[: part.size] = part
            self.sent.append(chunk)
            await self.source.capture_frame(rtc.AudioFrame(chunk.tobytes(), LINE_RATE, 1, FRAME))

    def _background(self, size: int) -> np.ndarray | None:
        if self.room_sound is None:
            return None
        start = len(self.sent) * FRAME
        return self.room_sound.take(np.arange(start, start + size), mode="wrap")

    async def _wait(self) -> None:
        """One frame in which the patient says nothing."""
        silence = np.zeros(FRAME, dtype=np.int16)
        noise = self._background(FRAME)
        await self._send(silence if noise is None else phone_line(silence, noise))

    async def play(self, pcm: np.ndarray) -> None:
        await self._send(phone_line(pcm, self._background(pcm.size)))
        await self.source.wait_for_playout()
        self.line_ended = time.monotonic()

    async def answer(self, limit: float, ear: Ear) -> tuple[str, str] | None:
        """Wait until the agent spoke and went quiet. None when it says nothing.

        Returns what the patient heard, and the agent's own text for the record. The patient
        decides with the first one only.
        """
        while time.monotonic() < limit:
            await self._wait()
            if self.line_ended and time.monotonic() - self.line_ended > PATIENCE_S:
                return None
            if self.texts and time.monotonic() - self.last_loud > QUIET_S:
                text = " ".join(self.texts)
                self.texts.clear()
                audio, self.new = voice_only(self.heard[self.new :]), len(self.heard)
                listening = asyncio.create_task(asyncio.to_thread(ear.hear, audio, LINE_RATE))
                while not listening.done():
                    await self._wait()
                return listening.result(), text
        raise TimeoutError("the call took too long")


def voice_only(frames: list[np.ndarray]) -> np.ndarray:
    """Without the silence around the voice: Whisper invents text when it hears nothing."""
    loud = [i for i, pcm in enumerate(frames) if np.abs(pcm).max(initial=0) > LOUD]
    if not loud:
        return np.zeros(LINE_RATE, dtype=np.int16)
    return np.concatenate(frames[max(loud[0] - 10, 0) : loud[-1] + 11])


def drug_error(truth: str, saved: str) -> str | None:
    """None when right. A wrong spelling that sounds right is not as bad as another drug."""
    if plain(truth) == plain(saved):
        return None
    if plain(saved) in {plain(d) for d in (*DRUG_LIST, *TEST_DRUGS)}:
        return "another real drug"
    return "misspelled" if likeness(truth, saved) >= SAME else "not a drug"


def outcome(truth: Visit, saved: list[Visit], handed_off: bool, error: str | None) -> str:
    wrong = differences(truth, saved)
    if saved and wrong:
        only_drug = len(wrong) == 1 and wrong[0].startswith("medication")
        misspelled = drug_error(truth.medication, saved[0].medication) == "misspelled"
        return "misspelled drug saved" if only_drug and misspelled else "wrong data saved"
    if handed_off:
        return "handed off"
    if error and not saved:
        return "unfinished"
    return "nothing saved" if wrong else "correct"


async def run_call(
    clinic: Clinic,
    ear: Ear,
    strategy: Strategy,
    truth: Visit,
    snr_db: float | None = None,
    voice: str = VOICES[0],
    seed: int = 0,
    limit_s: float = 240,
) -> tuple[dict, list[dict], np.ndarray, np.ndarray]:
    """The result, its trace, and both sides of the audio."""
    name = f"call-{time.time_ns()}"
    clinic.reset()
    traces.take()
    room_sound = None
    if snr_db is not None:
        room_sound = room_noise(
            await speak(OPENING, voice, LINE_RATE), snr_db, 60 * LINE_RATE, seed
        )
    phone, agent_room = Phone(rtc.Room(), room_sound), rtc.Room()
    session = build_session(ear, AGENT_VOICE)
    agent, caller = Receptionist(clinic, strategy), Caller(truth)
    turns: list[dict] = []
    understood: list[str] = []
    session.on(
        "user_input_transcribed",
        lambda e: understood.append(e.transcript) if e.is_final else None,
    )

    def now() -> float:
        return round(len(phone.sent) * FRAME / LINE_RATE, 1)

    error, line, unanswered = None, None, 0
    limit = time.monotonic() + limit_s
    try:
        await phone.connect(name)
        await agent_room.connect(URL, token("agent", name))
        await session.start(agent, room=agent_room)
        while True:
            if answer := await phone.answer(limit, ear):
                heard, text = answer
                turn = {"agent": text, "patient_heard": heard}
                turns.append(turn | {"end_s": now(), "refusals": agent.refusals})
                line = caller.reply(heard)
            else:
                unanswered += 1
            if line is None:
                break
            before = len(understood)
            await phone.play(await speak(line, voice, LINE_RATE))
            turns.append({"caller": line, "from": before, "end_s": now()})
    except TimeoutError as problem:
        error = str(problem)
    finally:
        await session.aclose()
        await agent_room.disconnect()
        await phone.room.disconnect()

    end = len(understood)
    for turn in reversed(turns):
        if "caller" in turn:
            start = turn.pop("from")
            turn["agent_understood"] = " ".join(understood[start:end])
            end = start
    saved = clinic.visits()
    spans = traces.take()
    result = {
        "code": code_version(),
        "strategy": strategy.value,
        "snr_db": snr_db,
        "voice": voice,
        "seed": seed,
        "outcome": outcome(truth, saved, agent.handed_off, error),
        "wrong": differences(truth, saved),
        "drug_error": drug_error(truth.medication, saved[0].medication) if saved else None,
        "error": error,
        "expected": asdict(truth),
        "asked_to_save": [asdict(v) for v in agent.asked],
        "saved": [asdict(v) for v in saved],
        "unanswered": unanswered,
        "answer_delays_s": [round(d, 2) for d in phone.delays],
        "stages": traces.by_stage(spans),
        "seconds": now(),
        "turns": turns,
    }
    silence = [np.zeros(0, dtype=np.int16)]
    return (
        result,
        spans,
        np.concatenate(silence + phone.sent),
        np.concatenate(silence + phone.heard),
    )


def save_call(out: Path, result: dict, spans: list[dict], sent, heard) -> None:
    out.mkdir(parents=True, exist_ok=True)
    write_stereo(out / "call.wav", sent, heard, LINE_RATE)
    for name, data in (("call", result), ("trace", spans)):
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


async def main() -> int:
    names = {s.name.lower().replace("_", "-"): s for s in Strategy}
    parser = argparse.ArgumentParser(description="One call, start to end")
    parser.add_argument("--strategy", choices=names, default="save")
    parser.add_argument("--drug", choices=TEST_DRUGS, default="losartán")
    parser.add_argument("--voice", choices=VOICES, default=VOICES[0])
    parser.add_argument("--noise", type=float, metavar="SNR_DB", help="lower is noisier")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "last")
    args = parser.parse_args()

    truth = next(p for p in patients() if p.medication == args.drug)
    traces.start()
    clinic = Clinic(ROOT / ".pgdata")
    await speak("Hola.", AGENT_VOICE)  # the first sentence is slow
    try:
        result, spans, sent, heard = await run_call(
            clinic,
            Ear(str(WHISPER)),
            names[args.strategy],
            truth,
            args.noise,
            args.voice,
            args.seed,
        )
    finally:
        clinic.close()
    save_call(args.out, result, spans, sent, heard)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["outcome"] in ("correct", "handed off") else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
