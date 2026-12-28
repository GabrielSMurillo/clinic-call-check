"""The receptionist: Whisper listens, Qwen decides, Kokoro speaks."""

import asyncio
import re
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

import numpy as np
from livekit import rtc
from livekit.agents import Agent, AgentSession, RunContext, StopResponse, function_tool, stt, tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN
from livekit.plugins import openai, silero

from app import traces
from app.audio import VOICE_RATE, speak
from app.clinic import Clinic, Visit, digits, plain
from app.drugs import match
from app.hearing import Ear
from app.letters import dictate, read_words

GREETING = "Clínica San Rafael, buenos días. ¿En qué le puedo ayudar?"
SAVED = "Su cita quedó guardada. Hasta luego."
HAND_OFF = "Lo comunico con una persona del equipo. Hasta luego."
ASK_SPELLING = "¿Me deletrea el medicamento con palabras? Por ejemplo: Ana, Bogotá, Carlos."
CORRECT_THIS = (
    "El paciente dice que hay un error en estos datos: {}. Cambia solo lo que acaba de corregir "
    "y llama a save_visit con los cinco datos."
)
MAX_REFUSALS = 2
MAX_REJECTIONS = 3
MIN_LETTERS = 4
INSTRUCTIONS = """\
Eres la recepcionista telefónica de la Clínica San Rafael. Hoy es lunes 4 de enero de 2027.
Hablas español. Responde siempre con una sola frase corta, sin listas ni símbolos.

Para agendar una cita necesitas cinco datos: nombre del paciente, fecha y hora, teléfono de
10 dígitos, medicamento que toma y dosis en miligramos.
- Pide un solo dato por turno, y solo los que falten.
- No preguntes otra vez un dato que el paciente ya dijo; la hora suele venir con la fecha.
- «Y cuarto» son 15 minutos y «y media» son 30. Sin minutos, la hora es en punto.
- Nunca inventes un dato. Usa exactamente lo que dijo el paciente.
- Cuando tengas los cinco, llama a save_visit. No digas que la cita quedó guardada antes de que
  la herramienta lo confirme.
"""


class LocalWhisper(stt.STT):
    def __init__(self, ear: Ear):
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self._ear = ear

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options):
        frame = rtc.combine_audio_frames(buffer)
        pcm = np.frombuffer(frame.data, dtype=np.int16)
        with traces.tracer.start_as_current_span("hearing"):
            text = await asyncio.to_thread(self._ear.hear, pcm, frame.sample_rate)
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="es", text=text)],
        )


def spoken(text: str) -> str:
    """Dictate phone numbers in groups, not as one very large number."""
    return re.sub(r"\d{10}", lambda m: dictate(m[0]), text)


class LocalVoice(tts.TTS):
    def __init__(self, voice: str):
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=False),
            sample_rate=VOICE_RATE,
            num_channels=1,
        )
        self.voice = voice

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return _LocalSpeech(tts=self, input_text=text, conn_options=conn_options)


class _LocalSpeech(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        output_emitter.initialize(
            request_id=uuid.uuid4().hex,
            sample_rate=VOICE_RATE,
            num_channels=1,
            mime_type="audio/pcm",
        )
        with traces.tracer.start_as_current_span("voice"):
            pcm = await speak(spoken(self.input_text), self._tts.voice)
        output_emitter.push(pcm.tobytes())
        output_emitter.flush()


def says_yes(text: str) -> bool:
    words = re.findall(r"\w+", plain(text))
    return bool({"si", "correcto", "correcta", "exacto"} & set(words)) and "no" not in words


DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def spoken_visit(visit: Visit) -> str:
    try:
        when = datetime.strptime(visit.starts_at, "%Y-%m-%d %H:%M")
        date = f"{DAYS[when.weekday()]} {when.day} de enero a las {when.hour}:{when:%M}"
    except ValueError:
        date = visit.starts_at
    return (
        f"{visit.patient}, {date}, teléfono {visit.phone}, "
        f"medicamento {visit.medication}, de {visit.dose_mg} miligramos"
    )


class Strategy(StrEnum):
    """What happens between hearing the data and saving it."""

    SAVE = "save at once"
    READ_BACK = "read back"
    SPELL = "spell the drug + read back"
    LIST = "drug list"
    LIST_READ_BACK = "drug list + read back"
    LIST_OR_SPELL = "drug list, else spell + read back"


@dataclass(frozen=True)
class Reply:
    text: str
    to_caller: bool = True  # False: a message for the model, which decides what to say


class Receptionist(Agent):
    """The model collects the data. This code decides what is read, agreed and saved."""

    def __init__(self, clinic: Clinic, strategy: Strategy):
        super().__init__(instructions=INSTRUCTIONS)
        self._clinic = clinic
        self._reads_back = strategy not in (Strategy.SAVE, Strategy.LIST)
        self._spells = strategy in (Strategy.SPELL, Strategy.LIST_OR_SPELL)
        self._uses_list = strategy in (
            Strategy.LIST,
            Strategy.LIST_READ_BACK,
            Strategy.LIST_OR_SPELL,
        )
        self._pending: Visit | None = None  # read to the caller, waiting for a yes
        self._to_spell: Visit | None = None  # waiting for the letters of the drug
        self._refused: Visit | None = None  # the caller just said that this is wrong
        self._heard: list[str] = []
        self.refusals = 0
        self.unclear_spellings = 0
        self.rejections = 0  # by the clinic
        self.asked: list[Visit] = []  # every visit that the model asked to save
        self.handed_off = False

    async def on_enter(self) -> None:
        self.session.say(GREETING)

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        if reply := self.caller_said(new_message.text_content or ""):
            self.session.say(reply.text)
            raise StopResponse()
        if self._refused:  # without this, the model asks for all five facts again
            turn_ctx.add_message(role="system", content=CORRECT_THIS.format(self._refused))
            self._refused = None

    def caller_said(self, text: str) -> Reply | None:
        """Handle a reply that needs no model. None: the model answers this turn."""
        self._heard.append(text)
        if self.handed_off:
            return Reply(HAND_OFF)
        if visit := self._to_spell:
            name = read_words(text)
            if len(name) >= MIN_LETTERS:
                self._to_spell = None
                return self._confirm(replace(visit, medication=name))
            self.unclear_spellings += 1
            return self._hand_off() if self.unclear_spellings > 1 else Reply(ASK_SPELLING)
        if visit := self._pending:
            self._pending = None  # only the first reply answers the question
            if says_yes(text):
                return self._save(visit)
            self.refusals += 1
            if self.refusals >= MAX_REFUSALS:
                return self._hand_off()
            self._refused = visit
        return None

    def request(self, visit: Visit) -> Reply:
        """The model has the five facts. Nothing here trusts it to have asked the caller."""
        self.asked.append(visit)
        if self.handed_off:
            return Reply(HAND_OFF)
        spells = self._spells
        if self._uses_list:
            lines = (visit.medication, *reversed(self._heard))
            drug = next((d for line in lines if (d := match(line))), None)
            if drug:
                visit, spells = replace(visit, medication=drug), False
            elif not spells:  # never guess: a real drug can be missing from the list
                return self._hand_off()
        if spells:
            self._to_spell = visit
            return Reply(ASK_SPELLING)
        return self._confirm(visit) if self._reads_back else self._save(visit)

    def _confirm(self, visit: Visit) -> Reply:
        self._pending = visit
        return Reply(f"Le leo los datos: {spoken_visit(visit)}. ¿Es correcto?")

    def _save(self, visit: Visit) -> Reply:
        if problem := self._clinic.book(visit):
            self.rejections += 1
            if self.rejections >= MAX_REJECTIONS:
                return self._hand_off()
            text = f"NO SE GUARDÓ. {problem} Corrige el dato si el paciente ya lo dijo, o pídelo."
            return Reply(text, to_caller=False)
        return Reply(SAVED)

    def _hand_off(self) -> Reply:
        self.handed_off = True
        self._pending = self._to_spell = None
        return Reply(HAND_OFF)

    @function_tool
    async def save_visit(
        self,
        context: RunContext,
        patient: str,
        date: str,
        time: str,
        phone: str,
        medication: str,
        dose_mg: int,
    ) -> str:
        """Guarda la cita cuando ya tienes los cinco datos. Si el paciente corrige un dato,
        vuelve a llamarla con todos los datos corregidos.

        Args:
            patient: Nombre y apellido del paciente.
            date: Fecha en formato AAAA-MM-DD.
            time: Hora en formato HH:MM de 24 horas.
            phone: Teléfono, solo los 10 dígitos.
            medication: Nombre del medicamento, sin la dosis.
            dose_mg: Dosis en miligramos.
        """
        reply = self.request(Visit(patient, f"{date} {time}", digits(phone), medication, dose_mg))
        if reply.to_caller:
            self.session.say(reply.text)
            raise StopResponse()
        return reply.text


def build_session(ear: Ear, voice: str) -> AgentSession:
    return AgentSession(
        stt=LocalWhisper(ear),
        vad=silero.VAD.load(),
        llm=openai.LLM.with_ollama(model="qwen3:4b-instruct", temperature=0),
        tts=LocalVoice(voice),
        turn_handling={
            "turn_detection": "vad",
            "endpointing": {"min_delay": 0.6, "max_delay": 2.0},
            "preemptive_generation": {"enabled": True},
        },
        user_away_timeout=None,
        aec_warmup_duration=None,
    )
