"""How Spanish words sound: compare what was heard with a known word, ignoring the spelling."""

import re
from difflib import SequenceMatcher

from app.clinic import plain

# Latin American Spanish, where "c", "s" and "z" sound the same before "e" and "i".
RULES = (
    (r"ch", "x"),
    (r"ph", "f"),
    (r"h", ""),
    (r"qu(?=[ei])", "k"),
    (r"c(?=[ei])|z", "s"),
    (r"c|q", "k"),
    (r"g(?=[ei])", "j"),
    (r"gu(?=[ei])", "g"),
    (r"v|w", "b"),
    (r"ll|y(?=[aeiou])", "y"),
    (r"y", "i"),
    (r"(.)\1+", r"\1"),
)


def key(text: str) -> str:
    """One string of sounds without spaces: "los hartán" and "losartán" are the same."""
    sounds = re.sub(r"[^a-z]", "", plain(text))
    for pattern, sound in RULES:
        sounds = re.sub(pattern, sound, sounds)
    return sounds


def likeness(a: str, b: str) -> float:
    """1 when two words sound the same, 0 when they share nothing."""
    return SequenceMatcher(None, key(a), key(b), autojunk=False).ratio()


def best_likeness(word: str, sentence: str) -> float:
    """The closest that any run of one to four words in the sentence sounds to `word`."""
    words = re.findall(r"[^\W\d_]+", sentence)
    spans = (words[i : i + n] for n in range(1, 5) for i in range(len(words) - n + 1))
    return max((likeness(word, "".join(span)) for span in spans), default=0.0)
