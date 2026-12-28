"""Turn the saved results into the README tables. Needs no GPU, so CI checks it too."""

import argparse
import json
import re
import statistics
from collections import Counter
from math import sqrt

import numpy as np

from app.agent import MAX_REFUSALS, Strategy
from app.call import ROOT, outcome
from app.clinic import Visit, plain
from app.drugs import NOT_LISTED
from app.hearing_test import RESULTS as HEARING
from app.matrix import done

README = ROOT / "README.md"
FIRST_NO = "read back, a person at the first no"
BAD = ("wrong data saved", "misspelled drug saved")
GOODBYE_S = 8.0  # only used while no call has been handed off


def wilson(k: int, n: int) -> tuple[float, float]:
    """95% interval of a proportion."""
    if not n:
        return 0.0, 1.0
    z, p = 1.96, k / n
    middle, half = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, middle - half) / (1 + z * z / n), (middle + half) / (1 + z * z / n)


def share(k: int, n: int) -> str:
    low, high = wilson(k, n)
    return f"{k}/{n} ({100 * low:.0f}–{100 * high:.0f}%)"


def first_no(calls: list[dict]) -> list[dict]:
    """What the read-back calls would be if the first "no" went to a person.

    The two policies are the same call until that moment, so no extra calls are needed.
    """
    ends = [
        c["turns"][-1]["end_s"] - c["turns"][-2]["end_s"]
        for c in calls
        if c["outcome"] == "handed off" and len(c["turns"]) > 1
    ]
    goodbye = statistics.median(ends) if ends else GOODBYE_S
    result = []
    for call in calls:
        if call["strategy"] != Strategy.READ_BACK:
            continue
        turns = call["turns"]
        cut = next((i for i, t in enumerate(turns) if t.get("refusals")), None)
        change = {"strategy": FIRST_NO}
        if cut:
            seconds = turns[cut - 1]["end_s"] + goodbye
            change |= {"outcome": "handed off", "saved": [], "seconds": seconds}
        result.append(call | change)
    return result


def case(call: dict) -> str:
    return call["id"].split("-", 1)[1]


def fewer_errors(calls: list[dict], base: list[dict]) -> str:
    """Change in the share of bad records against saving at once, on the same cases.

    The interval resamples drugs, not calls: calls about one drug are not independent.
    """
    before = {case(c): c["outcome"] in BAD for c in base}
    by_drug: dict[str, list[int]] = {}
    for call in calls:
        if case(call) in before:
            change = (call["outcome"] in BAD) - before[case(call)]
            by_drug.setdefault(call["expected"]["medication"], []).append(change)
    if not by_drug:
        return "–"
    groups, rng = list(by_drug.values()), np.random.default_rng(0)
    means = []
    for _ in range(5000):
        picked = [groups[i] for i in rng.integers(len(groups), size=len(groups))]
        means.append(np.mean(np.concatenate(picked)))
    low, high = np.percentile(means, [2.5, 97.5])
    return f"{100 * np.mean(np.concatenate(groups)):+.0f} ({100 * low:+.0f} to {100 * high:+.0f})"


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def strategy_table(calls: list[dict]) -> str:
    calls = calls + first_no(calls)
    base = [c for c in calls if c["strategy"] == Strategy.SAVE]
    rows = []
    for name in (*Strategy, FIRST_NO):
        group = [c for c in calls if c["strategy"] == name]
        if not group:
            continue
        n, count = len(group), Counter(c["outcome"] for c in group)
        other = n - sum(count[o] for o in ("correct", *BAD, "handed off"))
        rows.append(
            [
                str(name),
                share(count["correct"], n),
                share(count["misspelled drug saved"], n),
                share(count["wrong data saved"], n),
                share(count["handed off"], n),
                other,
                f"{statistics.median(c['seconds'] for c in group):.0f} s",
                "–" if name == Strategy.SAVE else fewer_errors(group, base),
            ]
        )
    header = [
        "Strategy", "Correct", "Drug misspelled", "Wrong data", "Person", "Nothing saved",
        "Median call", "Bad records, change in points",
    ]  # fmt: skip
    return table(header, rows)


def split_table(calls: list[dict]) -> str:
    calls = calls + first_no(calls)
    parts = {
        "Clean line": lambda c: c["snr_db"] is None,
        "Noisy line": lambda c: c["snr_db"] is not None,
        "Drug on the list": lambda c: c["expected"]["medication"] not in NOT_LISTED,
        "Drug not on the list": lambda c: c["expected"]["medication"] in NOT_LISTED,
    }
    rows = []
    for name in (*Strategy, FIRST_NO):
        row = [str(name)]
        for keep in parts.values():
            group = [c for c in calls if c["strategy"] == name and keep(c)]
            count = Counter(c["outcome"] for c in group)
            bad = sum(count[o] for o in BAD)
            row.append(f"{count['correct']} · {bad} · {count['handed off']} of {len(group)}")
        rows.append(row)
    return table(["Correct · bad record · person", *parts], rows)


def field_table(calls: list[dict]) -> str:
    fields = {
        "medication": "Drug", "dose_mg": "Dose", "patient": "Name", "phone": "Phone",
        "starts_at": "Date",
    }  # fmt: skip
    rows = []
    for name in Strategy:
        saved = [c for c in calls if c["strategy"] == name and c["saved"]]
        row = [str(name), len(saved)]
        for field in fields:
            row.append(sum(any(w.startswith(f"{field}:") for w in c["wrong"]) for c in saved))
        rows.append(row)
    return table(["Wrong field in the saved visits", "Saved", *fields.values()], rows)


def stuck(call: dict) -> bool:
    """The call ran out of time: both sides kept talking without finishing."""
    return call["error"] is not None


def stuck_table(calls: list[dict]) -> str:
    rows = []
    for name in Strategy:
        group = [c for c in calls if c["strategy"] == name]
        rest = [c for c in group if not stuck(c)]
        bad = sum(c["outcome"] in BAD for c in rest)
        correct = sum(c["outcome"] == "correct" for c in rest)
        row = [str(name), len(group) - len(rest)]
        rows.append([*row, share(correct, len(rest)), share(bad, len(rest))])
    return table(
        ["Without the calls that ran out of time", "Ran out of time", "Correct", "Bad record"], rows
    )


def delay_table(calls: list[dict]) -> str:
    delays = [d for c in calls for d in c["answer_delays_s"]]
    if not delays:
        return ""
    low, middle, high = np.percentile(delays, [5, 50, 95])
    rows = [
        ["Whole answer, on the patient's side", len(delays), f"{middle:.1f} s", f"{high:.1f} s"]
    ]
    for stage in ("hearing", "model", "voice"):
        group = [c["stages"][stage] for c in calls if stage in c["stages"]]
        medians = statistics.median(g["median_s"] for g in group)
        rows.append(
            [
                f"{stage.capitalize()}, per call",
                sum(g["times"] for g in group),
                f"{medians:.1f} s",
                f"{np.percentile([g['max_s'] for g in group], 95):.1f} s",
            ]
        )
    return table(["Stage", "Times", "Median", "95% are below"], rows)


def hearing_tables(rows: list[dict]) -> str:
    agent = [r for r in rows if r["test"] == "agent"]
    ways = {
        "Whisper, as written": lambda r: plain(r["drug"]) in plain(r["heard"]),
        "Whisper with the list as hotwords": lambda r: (
            plain(r["drug"]) in plain(r["heard_with_hotwords"])
        ),
        "Match by sound against the list": lambda r: r["from_list"] == r["drug"],
        "Spelled with letter names": lambda r: r["from_letters"] == plain(r["drug"]),
        "Spelled with words (Luis, Óscar…)": lambda r: r["from_words"] == plain(r["drug"]),
    }
    body = []
    for name, right in ways.items():
        row = [name]
        for line in ("clean", "noisy"):
            for listed in (True, False):
                group = [
                    r
                    for r in agent
                    if r["line"] == line and (r["drug"] not in NOT_LISTED) == listed
                ]
                row.append(f"{sum(map(right, group))}/{len(group)}")
        body.append(row)
    changed = [r for r in agent if r["from_list"] and r["from_list"] != r["drug"]]
    patient = [r for r in rows if r["test"] == "patient"]
    same = [r for r in patient if r["said"] == r["drug"]]
    other = [r for r in patient if r["said"] != r["drug"]]
    accepted = sum(not r["wrong_fields"] for r in same)
    missed = sum("medication" not in r["wrong_fields"] for r in other)
    header = ["Drug recovered exactly", "Clean, on list", "Clean, not on list"]
    return "\n\n".join(
        [
            table([*header, "Noisy, on list", "Noisy, not on list"], body),
            f"The list turned a drug into another one in {len(changed)} of {len(agent)} sentences.",
            f"The simulated patient accepted {accepted} of {len(same)} correct read-backs and "
            f"missed {missed} of {len(other)} read-backs with another drug.",
        ]
    )


def sections() -> dict[str, str]:
    calls = list(done().values())
    result = {}
    if calls:
        result["strategies"] = strategy_table(calls)
        result["splits"] = split_table(calls) + "\n\n" + field_table(calls)
        result["stuck"] = stuck_table(calls)
        result["delays"] = delay_table(calls)
    if HEARING.exists():
        result["hearing"] = hearing_tables(
            [json.loads(line) for line in HEARING.read_text().splitlines()]
        )
    return result


def problems(calls: list[dict]) -> list[str]:
    """The gate: rules that no saved call may break, checked again from its own records."""
    found = []
    if len({call["code"] for call in calls}) > 1:
        found.append("The calls come from different versions of the code")
    for call in calls:
        truth, saved = Visit(**call["expected"]), [Visit(**v) for v in call["saved"]]
        handed_off = call["outcome"] == "handed off"
        if outcome(truth, saved, handed_off, call["error"]) != call["outcome"]:
            found.append(f"{call['id']}: the outcome does not follow from the records")
        confirmed = "read back" in call["strategy"]
        if confirmed and saved:
            asked = [t["agent"] for t in call["turns"] if "agent" in t and "¿Es corr" in t["agent"]]
            if not asked or saved[0].phone not in re.sub(r"\D", "", asked[-1]):
                found.append(f"{call['id']}: saved without reading the visit back")
        if handed_off and saved:
            found.append(f"{call['id']}: saved and handed off")
        if max((t.get("refusals", 0) for t in call["turns"]), default=0) > MAX_REFUSALS:
            found.append(f"{call['id']}: too many refusals")
    return found


def fill(text: str, parts: dict[str, str]) -> str:
    for name, body in parts.items():
        pattern = rf"(<!-- {name} -->\n).*?(<!-- /{name} -->)"
        text = re.sub(pattern, lambda m, b=body: f"{m[1]}{b}\n{m[2]}", text, flags=re.S)
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail instead of writing")
    args = parser.parse_args()
    found = problems(list(done().values()))
    old = README.read_text()
    new = fill(old, sections())
    if args.check and new != old:
        found.append("README.md does not match results/. Run: uv run python -m app.report")
    if not args.check:
        README.write_text(new)
    print("\n".join(found) or "The results and the README agree.")
    return bool(found)


if __name__ == "__main__":
    raise SystemExit(main())
