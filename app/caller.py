"""The patient. A fixed script, so every call is comparable; it knows the truth.

It judges the agent by ear: `heard` is what Whisper understood from the agent's audio, and a drug
is right when it sounds right. "Clonacepán" for "clonazepam" passes, as it would with a person.
"""

import re
from dataclasses import dataclass, field

from app.clinic import SLOTS, Visit, digits, plain
from app.drugs import TEST_DRUGS
from app.letters import DIGITS, dictate, spell
from app.sound import best_likeness

SAME = 0.86  # chosen in the listener test: accepts every right drug and rejects every other drug
OPENING = "Buenos días, habla Marta Rojas. Necesito una cita."
YES = "Sí, todo está correcto."
REPEAT = "¿Me lo puede repetir, por favor?"
KIND = "Es una cita de control."
BOOKING = "Quiero pedir una cita médica."
GOODBYE = ("guardada", "hasta luego", "una persona del equipo")
WHEN = {  # how the patient says each slot
    "2027-01-12 08:00": "el martes doce de enero, a las ocho de la mañana",
    "2027-01-12 09:30": "el martes doce de enero, a las nueve y media de la mañana",
    "2027-01-13 10:15": "el miércoles trece de enero, a las diez y cuarto de la mañana",
    "2027-01-14 11:00": "el jueves catorce de enero, a las once de la mañana",
    "2027-01-19 14:30": "el martes diecinueve de enero, a las dos y media de la tarde",
    "2027-01-21 16:00": "el jueves veintiuno de enero, a las cuatro de la tarde",
}
NUMBERS = {name: str(i) for i, name in enumerate(DIGITS)} | {
    "un": "1", "diez": "10", "once": "11", "doce": "12", "trece": "13", "catorce": "14",
    "quince": "15", "dieciseis": "16", "diecinueve": "19", "veintiuno": "21", "veinticinco": "25",
    "treinta": "30", "media": "30", "cuarto": "15", "cincuenta": "50", "cien": "100",
    "quinientos": "500",
}  # fmt: skip
ASKS = {  # in this order: "teléfono" is more specific than "cita"
    "spelling": ("deletre", "con palabras"),
    "phone": ("telefono", "numero", "celular"),
    "medication": ("medicamento", "medicina", "dosis", "miligramos"),
    "date": ("fecha", "hora", "dia ", "cuando", "horario", "enero", "de la tarde"),
    "patient": ("nombre", "se llama"),
}
AGAIN = ("repet", "no entend", "no entiend")  # the agent did not understand the patient
WHICH_KIND = ("tipo de", "motivo")
GREETS = ("ayud", "servicio", "buenos dias")
FACTS = {"date": "Para el", "phone": "Mi teléfono", "medication": "Tomo"}  # and how each one starts


def patients() -> list[Visit]:
    """One patient for each test drug, with different phones and dates.

    No phone repeats a digit after 555: the patient's own Whisper drops one ("uno, uno nueve").
    """
    return [
        Visit("Marta Rojas", SLOTS[i % len(SLOTS)], f"31055501{(69 + 13 * i) % 100:02}", drug, dose)
        for i, (drug, dose) in enumerate(TEST_DRUGS.items())
    ]


def _numbers(text: str) -> str:
    """ "nueve y media" -> "9 y 30"."""
    return re.sub(r"[a-z]+", lambda m: NUMBERS.get(m[0], m[0]), plain(text))


def wrong_fields(heard: str, truth: Visit) -> list[str]:
    """Which facts sound missing or wrong when the agent reads the visit back."""
    text = _numbers(heard)
    day, hour, minute = (
        int(truth.starts_at[8:10]),
        int(truth.starts_at[11:13]),
        truth.starts_at[14:],
    )
    hours = f"(?:{hour}|{hour % 12 or 12})"
    clock = rf"\b{hours}\b" if minute == "00" else rf"\b{hours}\D{{1,5}}{minute}\b"
    checks = {
        "patient": best_likeness(truth.patient.split()[-1], heard) >= SAME,
        "date": bool(re.search(rf"\b{day}\b", text) and re.search(clock, text)),
        "phone": truth.phone in digits(text),
        "medication": best_likeness(truth.medication, heard) >= SAME
        and bool(re.search(rf"\b{truth.dose_mg}\s?m", text)),
    }
    return [name for name, right in checks.items() if not right]


@dataclass
class Caller:
    truth: Visit
    said: list[str] = field(default_factory=list)

    def reply(self, heard: str) -> str | None:
        """The next line, or None to hang up."""
        line = self._choose(heard)
        if line:
            self.said.append(line)
        return line

    def _line(self, name: str) -> str:
        truth = self.truth
        if name == "date":
            when = WHEN[truth.starts_at]
            if truth.starts_at.endswith(":00") and any("Para el" in line for line in self.said):
                when = when.replace(" de la ", " en punto de la ")  # asked again: "¿16:00 o 16:30?"
            return f"Para {when}."
        if name == "phone":
            return f"Mi teléfono es {dictate(truth.phone)}."
        if name == "spelling":
            return spell(truth.medication)
        if name == "medication":
            return f"Tomo {truth.medication}, de {truth.dose_mg} miligramos."
        return f"Me llamo {truth.patient}."

    def _next_fact(self) -> str:
        """A fact that the agent did not ask for yet, or each one in turn when it has them all."""
        said = " ".join(self.said)
        untold = [name for name, start in FACTS.items() if start not in said]
        return self._line(untold[0] if untold else list(FACTS)[len(self.said) % len(FACTS)])

    def _choose(self, heard: str) -> str | None:
        text = plain(heard)
        if not self.said:
            return OPENING
        # A whole visit has more digits than a phone. "La dosis es de 150, ¿correcto?" is a question
        # about one fact, and the patient answers only that one.
        if "correct" in text and len(digits(text)) > 10:
            wrong = wrong_fields(heard, self.truth)
            return "No. " + " ".join(self._line(name) for name in wrong) if wrong else YES
        if any(word in text for word in GOODBYE):
            return None
        for name, words in ASKS.items():
            if any(word in text for word in words):
                return self._line(name)
        # Outside the script. The patient always gives something new, or both sides repeat for ever.
        last = self.said[-1]
        if any(word in text for word in AGAIN):
            return last if last != REPEAT and self.said.count(last) < 2 else self._next_fact()
        if any(word in text for word in WHICH_KIND):
            return f"{KIND} {self._next_fact()}"
        if any(word in text for word in GREETS):
            return f"{BOOKING} {self._next_fact()}"
        return self._next_fact() if last == REPEAT else REPEAT
