"""Build a local page to listen to the calls: `uv run python -m app.demo`, then open site/."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from app.call import ROOT
from app.matrix import done

SITE = ROOT / "site"
SHOWN = ("losartán", "metimazol", "clonazepam")


def page(template: str, calls: list[dict]) -> str:
    data = json.dumps(calls, ensure_ascii=False).replace("<", "\\u003c")
    empty = '<script id="data" type="application/json">[]</script>'
    assert empty in template
    return template.replace(empty, empty.replace("[]", data))


def compress(wav: Path, m4a: Path) -> None:
    """Make the audio small enough to publish, with the tool that comes with macOS."""
    options = ["-f", "m4af", "-d", "aac@24000", "-b", "48000"]
    subprocess.run(["afconvert", *options, str(wav), str(m4a)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drugs", nargs="+", default=SHOWN)
    args = parser.parse_args()
    shutil.rmtree(SITE, ignore_errors=True)
    (SITE / "calls").mkdir(parents=True)
    shown = []
    for call in done().values():
        audio = ROOT / "runs" / call["id"] / "call.wav"
        wanted = call["expected"]["medication"] in args.drugs and call["seed"] == 0
        if wanted and audio.exists():
            name = f"calls/{len(shown)}.m4a"
            compress(audio, SITE / name)
            shown.append(call | {"audio": name})
    order = {s: i for i, s in enumerate(dict.fromkeys(c["strategy"] for c in shown))}
    shown.sort(key=lambda c: (c["expected"]["medication"], c["snr_db"] or 0, order[c["strategy"]]))
    template = (ROOT / "demo" / "index.html").read_text()
    (SITE / "index.html").write_text(page(template, shown))
    print(f"{len(shown)} calls in {SITE / 'index.html'}")


if __name__ == "__main__":
    main()
