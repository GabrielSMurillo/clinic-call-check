"""How well Whisper hears the drugs, without calls. About five minutes.

Four ways to get the drug from the patient, and one check of the patient's own ear: does it
accept the right drug and reject the others when the agent reads them back?
"""

import asyncio
import json
from itertools import product

import numpy as np

from app.agent import spoken, spoken_visit
from app.audio import LINE_RATE, phone_line, room_noise, speak
from app.call import AGENT_VOICE, ROOT, VOICES, WHISPER
from app.caller import Caller, patients, wrong_fields
from app.drugs import DRUG_LIST, TEST_DRUGS, match
from app.hearing import Ear
from app.letters import NAMES, WORDS, read_names, read_words, spell
from app.matrix import LINES

RESULTS = ROOT / "results" / "hearing.jsonl"
SEEDS = 3  # different noise; a clean line is always the same


def noisy(clip: np.ndarray, snr_db: float | None, seed: int) -> np.ndarray:
    noise = None if snr_db is None else room_noise(clip, snr_db, clip.size, seed)
    return phone_line(clip, noise)


async def main() -> None:
    ear, rows = Ear(str(WHISPER)), []
    hotwords = ", ".join(DRUG_LIST)

    for truth, voice in product(patients(), VOICES):
        drug = truth.medication
        lines = {
            "sentence": Caller(truth)._line("medication"),
            "letters": spell(drug, NAMES),
            "words": spell(drug, WORDS),
        }
        clips = {name: await speak(text, voice, LINE_RATE) for name, text in lines.items()}
        for line, snr in LINES.items():
            for seed in range(SEEDS if snr else 1):
                audio = {n: noisy(c, snr, seed) for n, c in clips.items()}
                heard = ear.hear(audio["sentence"], LINE_RATE)
                hinted = ear.hear(audio["sentence"], LINE_RATE, hotwords)
                row = {"test": "agent", "drug": drug, "voice": voice, "line": line, "seed": seed}
                rows.append(
                    row
                    | {
                        "heard": heard,
                        "heard_with_hotwords": hinted,
                        "from_list": match(heard),
                        "from_letters": read_names(ear.hear(audio["letters"], LINE_RATE)),
                        "from_words": read_words(ear.hear(audio["words"], LINE_RATE)),
                    }
                )

    # The patient's ear: the agent reads each drug to each patient, with the right dose.
    for truth in patients():
        text = "Le leo los datos: {}. ¿Es correcto?"
        for said in TEST_DRUGS:
            visit = truth.__class__(**(truth.__dict__ | {"medication": said}))
            clip = await speak(spoken(text.format(spoken_visit(visit))), AGENT_VOICE, LINE_RATE)
            heard = ear.hear(phone_line(clip), LINE_RATE)
            rows.append(
                {
                    "test": "patient",
                    "drug": truth.medication,
                    "said": said,
                    "heard": heard,
                    "wrong_fields": wrong_fields(heard, truth),
                }
            )
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"{len(rows)} rows in {RESULTS.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
