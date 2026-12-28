# Clinic Call Check

A phone agent can sound right and still save the wrong drug. This project calls a clinic's agent with real audio, in
Spanish, and compares three things: what the patient said, what the agent heard and what the clinic saved. Then it asks
which repair stops the mistake, and what that repair costs.

**[Listen to the calls](https://gabrielsmurillo.github.io/clinic-call-check/)**

> Everything is invented: the clinic, the patient and the visit. The voices are synthetic. The agent answers as "Clínica
> San Rafael". That name was made up for this test, and the project has no relation with any real clinic or hospital of
> that name. Do not use it with real patients.

```mermaid
flowchart LR
    P[Scripted patient<br/>knows the truth] -->|8 kHz phone audio| L((LiveKit room))
    L --> W[Whisper small]
    W --> Q[Qwen3 4B<br/>collects the data]
    Q --> G{Repair<br/>in code}
    G -->|asks, reads back| V[Voice] --> L
    G -->|agreed| D[(Postgres)]
    L -->|the patient listens too| P
    D --> C[Compare with the truth]
    P --> C
```

## Results

480 calls: six strategies, ten drugs, a clean and a noisy line, two voices and two repeats.

- **The list first, and spelling only when nothing matches, had the most correct calls:** 64 of 80. On a clean line all
  40 were correct. It kept what the list does well (no bad record in 48 calls about drugs on the list) and saved 24 of the
  32 visits that the list alone sends to a person.
- **Its weak point is a noisy line and a drug that is not on the list.** It saved 6 misspelled names in those 16 calls,
  such as "metimazo", and the patient said yes to each one. Five of the six had lost the last letter.
- **Reading back is not enough.** Alone, it saved the wrong drug name in 48 of 80 calls. "Metimasol" sounds like
  "metimazol", so nobody on the phone can hear the mistake.
- **Always spelling gets 58 of 80 right, but it spells what the list already knows.** It saved 8 bad records about drugs on
  the list, and the median call took 32 seconds more than saving at once. The list with spelling took 27 more.
- **A drug list never saved a wrong drug here, but it only knows its own drugs.** It saved 45 of 48 visits correctly when
  the drug was on the list, and sent all 32 to a person when it was not. The median call took the same time.
- **Phone, dose and date were almost always right in the saved visits:** one wrong dose (2500 mg instead of 500) in 369,
  so these calls cannot say which repair protects them.

A clinic with a good list should start with the list and ask for the spelling when nothing matches. The intervals of the
two strategies with spelling overlap (64 and 58 correct), so that order between them is likely, not proven. If a
misspelled drug is worse than a busy person at the desk, the list alone is safer: 1 bad record against 6.

<!-- strategies -->
| Strategy | Correct | Drug misspelled | Wrong data | Person | Nothing saved | Median call | Bad records, change in points |
| --- | --- | --- | --- | --- | --- | --- | --- |
| save at once | 17/80 (14–31%) | 45/80 (45–67%) | 17/80 (14–31%) | 0/80 (0–5%) | 1 | 62 s | – |
| read back | 18/80 (15–33%) | 47/80 (48–69%) | 1/80 (0–7%) | 10/80 (7–22%) | 4 | 81 s | -18 (-40 to -1) |
| spell the drug + read back | 58/80 (62–81%) | 11/80 (8–23%) | 2/80 (1–9%) | 9/80 (6–20%) | 0 | 94 s | -61 (-85 to -32) |
| drug list | 45/80 (45–67%) | 0/80 (0–5%) | 1/80 (0–7%) | 33/80 (31–52%) | 1 | 63 s | -76 (-96 to -52) |
| drug list + read back | 36/80 (35–56%) | 0/80 (0–5%) | 1/80 (0–7%) | 40/80 (39–61%) | 3 | 79 s | -76 (-96 to -51) |
| drug list, else spell + read back | 64/80 (70–87%) | 6/80 (3–15%) | 0/80 (0–5%) | 5/80 (3–14%) | 5 | 89 s | -70 (-89 to -50) |
| read back, a person at the first no | 17/80 (14–31%) | 45/80 (45–67%) | 1/80 (0–7%) | 16/80 (13–30%) | 1 | 81 s | -20 (-42 to -2) |
<!-- /strategies -->

Each count has its 95% interval. The last column compares each strategy with saving at once on the same cases, and its
interval resamples drugs, because calls about one drug are not independent. "A person at the first no" is computed from
the read-back calls: both policies are the same call until the patient says no.

<!-- splits -->
| Correct · bad record · person | Clean line | Noisy line | Drug on the list | Drug not on the list |
| --- | --- | --- | --- | --- |
| save at once | 12 · 28 · 0 of 40 | 5 · 34 · 0 of 40 | 17 · 30 · 0 of 48 | 0 · 32 · 0 of 32 |
| read back | 12 · 24 · 3 of 40 | 6 · 24 · 7 of 40 | 18 · 19 · 7 of 48 | 0 · 29 · 3 of 32 |
| spell the drug + read back | 38 · 0 · 2 of 40 | 20 · 13 · 7 of 40 | 32 · 8 · 8 of 48 | 26 · 5 · 1 of 32 |
| drug list | 24 · 0 · 16 of 40 | 21 · 1 · 17 of 40 | 45 · 1 · 1 of 48 | 0 · 0 · 32 of 32 |
| drug list + read back | 20 · 0 · 20 of 40 | 16 · 1 · 20 of 40 | 36 · 1 · 8 of 48 | 0 · 0 · 32 of 32 |
| drug list, else spell + read back | 40 · 0 · 0 of 40 | 24 · 6 · 5 of 40 | 40 · 0 · 3 of 48 | 24 · 6 · 2 of 32 |
| read back, a person at the first no | 12 · 24 · 4 of 40 | 5 · 22 · 12 of 40 | 17 · 18 · 12 of 48 | 0 · 28 · 4 of 32 |

| Wrong field in the saved visits | Saved | Drug | Dose | Name | Phone | Date |
| --- | --- | --- | --- | --- | --- | --- |
| save at once | 79 | 62 | 0 | 1 | 0 | 0 |
| read back | 66 | 48 | 0 | 0 | 0 | 0 |
| spell the drug + read back | 71 | 13 | 0 | 1 | 0 | 0 |
| drug list | 46 | 0 | 1 | 0 | 0 | 0 |
| drug list + read back | 37 | 0 | 0 | 1 | 0 | 0 |
| drug list, else spell + read back | 70 | 6 | 0 | 0 | 0 | 0 |
<!-- /splits -->

### Hearing, without the rest of the call

<!-- hearing -->
| Drug recovered exactly | Clean, on list | Clean, not on list | Noisy, on list | Noisy, not on list |
| --- | --- | --- | --- | --- |
| Whisper, as written | 6/12 | 0/8 | 11/36 | 0/24 |
| Whisper with the list as hotwords | 8/12 | 1/8 | 21/36 | 3/24 |
| Match by sound against the list | 12/12 | 0/8 | 33/36 | 0/24 |
| Spelled with letter names | 0/12 | 0/8 | 0/36 | 0/24 |
| Spelled with words (Luis, Óscar…) | 12/12 | 8/8 | 29/36 | 18/24 |

The list turned a drug into another one in 0 of 80 sentences.

The simulated patient accepted 10 of 10 correct read-backs and missed 0 of 90 read-backs with another drug.
<!-- /hearing -->

### Calls that ran out of time

A call ends after four minutes. In 14 calls both sides kept repeating themselves until then. In three of them the agent
said "Cita agendada" and had saved nothing. The tables above keep those calls. This one leaves them out:

<!-- stuck -->
| Without the calls that ran out of time | Ran out of time | Correct | Bad record |
| --- | --- | --- | --- |
| save at once | 1 | 17/79 (14–32%) | 62/79 (68–86%) |
| read back | 4 | 18/76 (16–34%) | 48/76 (52–73%) |
| spell the drug + read back | 0 | 58/80 (62–81%) | 13/80 (10–26%) |
| drug list | 1 | 45/79 (46–67%) | 1/79 (0–7%) |
| drug list + read back | 3 | 36/77 (36–58%) | 1/77 (0–7%) |
| drug list, else spell + read back | 5 | 64/75 (76–92%) | 6/75 (4–16%) |
<!-- /stuck -->

### Delay

<!-- delays -->
| Stage | Times | Median | 95% are below |
| --- | --- | --- | --- |
| Whole answer, on the patient's side | 3082 | 1.9 s | 3.7 s |
| Hearing, per call | 3092 | 0.2 s | 0.4 s |
| Model, per call | 3125 | 0.6 s | 2.7 s |
| Voice, per call | 5686 | 0.1 s | 0.8 s |
<!-- /delays -->

## The repairs

| Strategy | Before saving |
| --- | --- |
| Save at once | Nothing. |
| Read back | The code reads the visit aloud and needs a yes to exactly that data. |
| Spell + read back | The patient spells the drug with words ("Luis, Óscar, Sofía…"). |
| Drug list | The drug must sound like one on the clinic's list. If none is close, a person takes the call. |
| Drug list + read back | Both. |
| Drug list, else spell + read back | The list first. Only when no drug on it is close, the patient spells it. Then the read-back. |

With read-back, a person takes the call after the second no, and nothing is saved.

## Choices

- **The model collects, the code decides.** What is read aloud, what counts as a yes and what is saved do not depend on
  the prompt. The read-back is the exact row that will be saved.
- **The patient judges by ear.** It hears the agent's audio through the same kind of phone line and compares sounds.
  "Clonacepán" passes for "clonazepam", as it would with a person, so a yes does not prove the spelling.
- **The list does not guess.** Four of the ten test drugs are missing from it on purpose, because a real list is never
  complete. Those calls should end with a person or with a spelled name, not with a similar drug.
- **The database decides the result.** What the agent says at the end does not count.

## Run it

Needs macOS on Apple Silicon, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) and LiveKit
(`brew install livekit`). It uses no API keys.

```bash
uv sync
ollama pull qwen3:4b-instruct
uv run hf download Systran/faster-whisper-small --local-dir .models/whisper-small
uv run hf download hexgrad/Kokoro-82M config.json kokoro-v1_0.pth voices/ef_dora.pt voices/em_alex.pt \
  voices/em_santa.pt --local-dir .models/kokoro
```

| Command | What it does |
| --- | --- |
| `uv run python -m app.matrix` | Runs every call, in real time. It takes hours, and continues where it stopped. |
| `uv run python -m app.hearing_test` | Runs the hearing test, in minutes. |
| `uv run python -m app.report` | Writes the tables above from `results/`. |
| `uv run python -m app.demo` | Builds `site/index.html`, to listen to the calls. |
| `uv run pytest` | Runs the tests. They need no GPU. |

For one call, start `livekit-server --dev --bind 127.0.0.1` and run
`uv run python -m app.call --strategy read-back --drug metimazol --noise 10`. Each call leaves `call.wav` (left: patient,
right: agent), `call.json` and `trace.json` (OpenTelemetry spans, without what was said).

CI runs the tests and checks that these tables match the saved calls and that no call broke a rule, such as saving
without a read-back.

## Limits

- The patient follows a script and always spells and corrects well. People do not.
- Both sides hear with Whisper small. The patient's ear can share the agent's mistakes, or refuse a correct read-back.
- Two synthetic patient voices, one patient name and ten drugs. The noise is pink noise at 10 dB, not a real room.
- The patient's Whisper drops a digit of one phone number, the one in the losartán calls, and then refuses a correct
  read-back. It happened in 16 calls, and 12 of them saved nothing. It hurts only the strategies that read back. It
  explains most of the gap between the drug list (45 correct) and the list with read-back (36): without losartán they are
  38 and 35 of 72.
- In 3 of the 480 calls the agent read an internal notice to the patient, word for word: "NO SE GUARDÓ. Ese horario no
  existe…". It is a message for the model, and nothing in the code stops the model from repeating it. It is not fixed,
  because a change in the agent means running every call again.
- A small speech model and a small language model on a laptop. Larger ones hear better, so the size of these numbers does
  not transfer. The comparison between repairs is the point.
- Calls run again when Whisper took more than 4 seconds for a sentence, because another program was using the computer.
- The computer slept in the middle of one call. That call ran again with the same code, and the first try is in
  `results/call-interrupted-by-sleep.jsonl`. Both were correct.

The voices are [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), with an Apache 2.0 license.

## Related work

- [τ-Elicitation](https://arxiv.org/abs/2609.13602) is the closest. It compares agents that choose how to verify with a
  fixed protocol of spelling plus read-back, in English: 15 to 37 more points of exact values, for 21 to 28 more seconds.
  Its caller does not listen to the agent's audio.
- [CareCall-Bench](https://arxiv.org/abs/2612.16375) tests hospital front-desk agents in English and Hinglish, also over
  a noisy 8 kHz line.
- [SpeechEvalX](https://arxiv.org/abs/2610.17619) measures which misheard words change a tool call.
- [τ-Multilingual](https://arxiv.org/abs/2609.35820) tests full-duplex voice agents in six languages, Spanish included.
- [Popoca Moran et al.](https://arxiv.org/abs/2611.19118) compare Pipecat, LiveKit and GPT-Live in Spanish. They propose
  confirming each amount, and leave measuring it for future work.

What this adds is small: it separates the repairs, checks them in Spanish with a patient that hears the read-back, and
tests whether a drug list turns one drug into another.
