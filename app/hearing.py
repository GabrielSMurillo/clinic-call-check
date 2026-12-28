"""Whisper on this machine. The agent and the simulated patient both hear with it."""

import platform

import numpy as np
from faster_whisper import WhisperModel

from app.audio import resample

RATE = 16000


class Ear:
    def __init__(self, path: str):
        gpu = platform.system() == "Darwin"  # about 8 times faster than the CPU on an Apple M5
        self._model = WhisperModel(
            path, device="mps" if gpu else "cpu", compute_type="float16" if gpu else "int8"
        )
        self.hear(np.zeros(RATE, dtype=np.int16), RATE)  # the first run is slow

    def hear(self, pcm: np.ndarray, rate: int, hotwords: str | None = None) -> str:
        """One pass only: Whisper's own retries took up to 24 s on a noisy sentence."""
        segments, _ = self._model.transcribe(
            resample(pcm, rate, RATE).astype(np.float32) / 32768,
            language="es",
            beam_size=1,
            temperature=0,
            max_new_tokens=200,
            condition_on_previous_text=False,
            hotwords=hotwords,
        )
        return " ".join(s.text.strip() for s in segments)
