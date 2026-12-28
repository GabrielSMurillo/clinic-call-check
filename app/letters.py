"""Spelling a word aloud in Spanish, and reading it back from a transcript."""

import re

from app.clinic import plain
from app.sound import likeness

NAMES = {
    "a": "a", "b": "be", "c": "ce", "d": "de", "e": "e", "f": "efe", "g": "ge", "h": "hache",
    "i": "i", "j": "jota", "k": "ka", "l": "ele", "m": "eme", "n": "ene", "o": "o", "p": "pe",
    "q": "cu", "r": "erre", "s": "ese", "t": "te", "u": "u", "v": "uve", "w": "doble uve",
    "x": "equis", "y": "ye", "z": "zeta",
}  # fmt: skip
WORDS = {
    "a": "Ana", "b": "Bogotá", "c": "Carlos", "d": "Daniel", "e": "Elena", "f": "Francia",
    "g": "Gato", "h": "Hotel", "i": "Irene", "j": "Juan", "k": "Kilo", "l": "Luis", "m": "María",
    "n": "Natalia", "o": "Óscar", "p": "Pedro", "q": "Queso", "r": "Rosa", "s": "Sofía",
    "t": "Tomás", "u": "Uruguay", "v": "Venezuela", "w": "Whisky", "x": "Xilófono", "y": "Yate",
    "z": "Zapato",
}  # fmt: skip
CLEAR = 0.6  # below this, a word does not sound like any word of the alphabet


DIGITS = ("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve")


def dictate(phone: str) -> str:
    """ "3105550167" -> "tres uno cero, cinco cinco cinco, cero uno, seis siete"."""
    groups = (phone[:3], phone[3:6], phone[6:8], phone[8:])
    return ", ".join(" ".join(DIGITS[int(d)] for d in group) for group in groups)


def spell(word: str, alphabet: dict[str, str] = WORDS) -> str:
    return ", ".join(alphabet[c] for c in plain(word) if c in alphabet) + "."


def read_words(heard: str) -> str:
    """ "Luis, Oscar, Copia" -> "los": each word is the closest one of the alphabet by sound."""
    letters = []
    for word in re.findall(r"[^\W\d_]{3,}", heard):
        score, letter = max((likeness(word, known), c) for c, known in WORDS.items())
        if score >= CLEAR:
            letters.append(letter)
    return "".join(letters)


def read_names(heard: str) -> str:
    """ "L-O-S, a, erre" -> "losar". Only for the hearing test: Whisper rarely gets this right."""
    names = {name: letter for letter, name in NAMES.items()}
    words = re.findall(r"[a-zñ]+", plain(heard))
    return "".join(w if len(w) == 1 else names.get(w, "") for w in words)
