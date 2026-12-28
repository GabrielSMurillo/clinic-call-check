"""Run every call of the experiment, one at a time. Run it again to continue where it stopped."""

import argparse
import asyncio
import json
import random
import socket
import subprocess
import time
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from app import traces
from app.agent import Strategy
from app.audio import speak
from app.call import AGENT_VOICE, ROOT, VOICES, WHISPER, code_version, run_call, save_call
from app.caller import patients
from app.clinic import Clinic, Visit
from app.hearing import Ear

RESULTS = ROOT / "results" / "calls.jsonl"
NOISY = 10.0  # dB of voice over noise, as in the noisy calls of tau-Elicitation
LINES = {"clean": None, "noisy": NOISY}
TOO_SLOW_S = 4.0  # hearing one sentence takes about 0.7 s when nothing else uses the computer


@dataclass(frozen=True)
class Case:
    strategy: Strategy
    truth: Visit
    line: str
    voice: str
    repeat: int

    @property
    def id(self) -> str:
        parts = (self.strategy.name, self.truth.medication, self.line, self.voice, self.repeat)
        return "-".join(map(str, parts)).lower()


def cases(repeats: int) -> list[Case]:
    """Each repeat is complete before the next one starts, in a fixed random order, so that a
    slow hour of the computer does not fall on one strategy only."""
    plan = []
    for repeat in range(repeats):
        block = [Case(*c, repeat) for c in product(Strategy, patients(), LINES, VOICES)]
        random.Random(repeat).shuffle(block)
        plan += block
    return plan


def done(path: Path = RESULTS) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["id"]: r for r in map(json.loads, path.read_text().splitlines())}


def livekit() -> subprocess.Popen | None:
    """Start the call server unless it is already running."""
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 7880)) == 0:
            return None
    command = ["livekit-server", "--dev", "--bind", "127.0.0.1"]
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    return server


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--only", help="run the cases whose name contains this text")
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args()

    finished = done(args.results)
    if any(r["code"] != code_version() for r in finished.values()):
        raise SystemExit(
            "The code changed since the first saved call. Move that file and start over."
        )
    todo = [c for c in cases(args.repeats) if c.id not in finished and (args.only or "") in c.id]
    todo = todo[: args.max_calls]
    args.results.parent.mkdir(parents=True, exist_ok=True)
    traces.start()
    server, clinic = livekit(), Clinic(ROOT / ".pgdata")
    try:
        ear = Ear(str(WHISPER))
        await speak("Hola.", AGENT_VOICE)  # the first sentence is slow
        total, slow_in_a_row = len(todo), 0
        while todo:
            case = todo.pop(0)
            noise = LINES[case.line]
            result, spans, sent, heard = await run_call(
                clinic, ear, case.strategy, case.truth, noise, case.voice, case.repeat
            )
            if result["stages"].get("hearing", {}).get("max_s", 0) > TOO_SLOW_S:
                # Another program was using the computer. Repeat the call, whatever its result.
                print(f"{case.id}: the computer was too slow, it will run again", flush=True)
                todo.append(case)
                slow_in_a_row += 1
                if slow_in_a_row == 5:
                    raise SystemExit("The computer is too busy. Run this again later.")
                continue
            slow_in_a_row = 0
            save_call(ROOT / "runs" / case.id, result, spans, sent, heard)
            with args.results.open("a") as file:
                file.write(json.dumps({"id": case.id} | result, ensure_ascii=False) + "\n")
            drug = [v["medication"] for v in result["saved"]]
            print(
                f"{total - len(todo)}/{total} {case.id}: "
                f"{result['outcome']} {drug} {result['seconds']} s",
                flush=True,
            )
    finally:
        clinic.close()
        if server:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    asyncio.run(main())
