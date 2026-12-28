"""The clinic's records. A visit is saved whole or not at all."""

import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

import pgserver
import psycopg
from psycopg.rows import dict_row

SCHEMA = """
DROP TABLE IF EXISTS visits, slots;
CREATE TABLE slots (starts_at timestamp PRIMARY KEY);
CREATE TABLE visits (
    id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    starts_at timestamp NOT NULL UNIQUE REFERENCES slots,
    patient text NOT NULL,
    phone text NOT NULL CHECK (phone ~ '^[0-9]{10}$'),
    medication text NOT NULL,
    dose_mg int NOT NULL CHECK (dose_mg > 0)
);
"""
SLOTS = (
    "2027-01-12 08:00",
    "2027-01-12 09:30",
    "2027-01-13 10:15",
    "2027-01-14 11:00",
    "2027-01-19 14:30",
    "2027-01-21 16:00",
)


@dataclass(frozen=True)
class Visit:
    patient: str
    starts_at: str  # "2027-01-12 09:30"
    phone: str
    medication: str
    dose_mg: int


def plain(text: str) -> str:
    """Lower case without accents, so "Losartán" and "losartan" are the same."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


class Clinic:
    def __init__(self, data_dir: Path):
        self._server = pgserver.get_server(data_dir, cleanup_mode="stop")
        self._db = psycopg.connect(self._server.get_uri(), autocommit=True, row_factory=dict_row)
        self.reset()

    def reset(self) -> None:
        self._db.execute(SCHEMA)
        for slot in SLOTS:
            self._db.execute("INSERT INTO slots VALUES (%s)", [slot])

    def book(self, visit: Visit) -> str | None:
        """Save the visit. Returns the reason when the clinic rejects it."""
        try:
            self._db.execute(
                "INSERT INTO visits (patient, starts_at, phone, medication, dose_mg) VALUES "
                "(%(patient)s, %(starts_at)s, %(phone)s, %(medication)s, %(dose_mg)s)",
                asdict(visit),
            )
        except psycopg.errors.UniqueViolation:
            return "Ese horario ya está ocupado."
        except psycopg.errors.ForeignKeyViolation:
            free = ", ".join(s[11:] for s in SLOTS if s.startswith(visit.starts_at[:10]))
            return f"Ese horario no existe. Ese día hay: {free or 'nada libre'}."
        except psycopg.errors.CheckViolation:
            return "El teléfono debe tener 10 dígitos y la dosis debe ser mayor que cero."
        except psycopg.errors.DataError:
            return "La fecha o la hora no son válidas."
        return None

    def visits(self) -> list[Visit]:
        rows = self._db.execute(
            "SELECT patient, to_char(starts_at, 'YYYY-MM-DD HH24:MI') AS starts_at, phone, "
            "medication, dose_mg FROM visits ORDER BY id"
        )
        return [Visit(**row) for row in rows]

    def close(self) -> None:
        self._db.close()
        self._server.cleanup()


def differences(expected: Visit, saved: list[Visit]) -> list[str]:
    """Fields that are wrong in the records. An empty list means the call was correct."""
    if len(saved) != 1:
        return [f"visits: expected 1, saved {len(saved)}"]
    want, got = asdict(expected), asdict(saved[0])
    return [
        f"{field}: expected {want[field]}, saved {got[field]}"
        for field in want
        if plain(str(want[field])) != plain(str(got[field]))
    ]
