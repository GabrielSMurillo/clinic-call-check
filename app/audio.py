"""Speech and the phone line. Everything is mono 16-bit PCM."""

import asyncio
import os
import platform
import threading
import warnings
import wave
from functools import cache
from pathlib import Path

import numpy as np
from livekit import rtc

LINE_RATE = 8000
VOICE_RATE = 24000
KOKORO = Path(__file__).parent.parent / ".models" / "kokoro"  # Apache 2.0, see the README

_one_at_a_time = threading.Lock()


def resample(pcm: np.ndarray, rate: int, new_rate: int) -> np.ndarray:
    if rate == new_rate:
        return pcm
    resampler = rtc.AudioResampler(rate, new_rate)
    frame = rtc.AudioFrame(pcm.tobytes(), rate, 1, pcm.size)
    frames = [*resampler.push(frame), *resampler.flush()]
    return np.concatenate([np.frombuffer(f.data, dtype=np.int16) for f in frames])


@cache
def _kokoro():
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    warnings.filterwarnings("ignore", module="torch")
    from kokoro import KModel, KPipeline  # slow to import, and CI does not install it

    repo = "hexgrad/Kokoro-82M"
    files = {"config": str(KOKORO / "config.json"), "model": str(KOKORO / "kokoro-v1_0.pth")}
    model = KModel(repo_id=repo, **files).to("mps" if platform.system() == "Darwin" else "cpu")
    return KPipeline(lang_code="e", repo_id=repo, model=model.eval())


def _speak(text: str, voice: str) -> np.ndarray:
    with _one_at_a_time:
        parts = _kokoro()(text, voice=str(KOKORO / "voices" / f"{voice}.pt"))
        audio = np.concatenate([part.audio.cpu().numpy() for part in parts])
    return (np.clip(audio, -1, 1) * 32767).astype(np.int16)


async def speak(text: str, voice: str, rate: int = VOICE_RATE) -> np.ndarray:
    return resample(await asyncio.to_thread(_speak, text, voice), VOICE_RATE, rate)


def mu_law(pcm: np.ndarray) -> np.ndarray:
    """Encode and decode as G.711 does (continuous curve, 8 bits), with its rounding loss."""
    x = pcm.astype(np.float64) / 32768
    code = np.sign(x) * np.log1p(255 * np.abs(x)) / np.log(256)
    code = np.round(code * 127) / 127
    return (np.sign(code) * (np.power(256, np.abs(code)) - 1) / 255 * 32767).astype(np.int16)


def room_noise(voice: np.ndarray, snr_db: float, size: int, seed: int = 0) -> np.ndarray:
    """Pink noise, like a busy room, `snr_db` below the voice (measured without its pauses)."""
    frame = LINE_RATE // 50  # 20 ms
    powers = np.mean(voice[: voice.size // frame * frame].reshape(-1, frame).astype(float) ** 2, 1)
    speech = powers > 300**2
    power = powers[speech].mean() if speech.any() else 0.0
    spectrum = np.fft.rfft(np.random.default_rng(seed).normal(size=size))
    spectrum /= np.sqrt(np.maximum(np.arange(spectrum.size), 1))
    noise = np.fft.irfft(spectrum, size)
    return noise * np.sqrt(power / 10 ** (snr_db / 10) / np.mean(noise**2))


def phone_line(pcm: np.ndarray, noise: np.ndarray | None = None) -> np.ndarray:
    """What the other side hears: the voice and the room, in an 8 kHz call."""
    x = pcm.astype(np.float64)
    if noise is not None:
        x += noise
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(x.size, 1 / LINE_RATE)
    spectrum[(freqs < 300) | (freqs > 3400)] = 0  # the band of a phone call
    return mu_law(np.clip(np.fft.irfft(spectrum, x.size), -32768, 32767))


def write_stereo(path: Path, left: np.ndarray, right: np.ndarray, rate: int) -> None:
    size = max(left.size, right.size)
    both = np.zeros((size, 2), dtype=np.int16)
    both[: left.size, 0], both[: right.size, 1] = left, right
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(both.tobytes())
