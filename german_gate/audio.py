"""Text-to-speech (edge-tts), playback and microphone recording."""
from __future__ import annotations

import asyncio
import hashlib
import random
import tempfile
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd

from .config import CACHE_DIR

TTS_RATE = 24000
REC_RATE = 16000


async def _synth(text: str, voice: str, rate: str, out: Path) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate).save(str(out))


def _decode(path: Path) -> np.ndarray:
    """mp3 -> mono float32 at TTS_RATE using PyAV (already installed with faster-whisper)."""
    import av

    out: list[np.ndarray] = []
    with av.open(str(path)) as container:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=TTS_RATE)
        for frame in container.decode(audio=0):
            out += [f.to_ndarray().reshape(-1) for f in resampler.resample(frame)]
        out += [f.to_ndarray().reshape(-1) for f in resampler.resample(None)]
    return np.concatenate(out).astype(np.float32) if out else np.zeros(1, dtype=np.float32)


def synthesize_lines(
    lines: list[tuple[str, str]], voices: list[str], slow: bool = False, shuffle: bool = True
) -> np.ndarray:
    """lines = [(speaker, text)]. Returns mono float32 audio at TTS_RATE with short pauses between lines.

    Each line's mp3 is cached on disk, so replays (and the offline bank, with shuffle=False) need no network.
    """
    pool = list(voices)
    if shuffle:
        random.shuffle(pool)
    speaker_voice = {"A": pool[0], "B": pool[1 % len(pool)]}
    rate = "-25%" if slow else "+0%"
    pause = np.zeros(int(TTS_RATE * 0.45), dtype=np.float32)
    chunks: list[np.ndarray] = []
    for speaker, text in lines:
        voice = speaker_voice.get(speaker, pool[0])
        key = hashlib.sha1(f"{voice}|{rate}|{text}".encode()).hexdigest()
        mp3 = CACHE_DIR / f"{key}.mp3"
        if not mp3.exists():
            tmp = mp3.with_suffix(".part")
            asyncio.run(_synth(text, voice, rate, tmp))
            tmp.replace(mp3)
        chunks += [_decode(mp3), pause]
    return np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)


def play(audio: np.ndarray, rate: int = TTS_RATE) -> None:
    sd.stop()
    sd.play(audio, rate)


def stop_playback() -> None:
    sd.stop()


def has_microphone() -> bool:
    try:
        sd.query_devices(kind="input")
        return True
    except Exception:
        return False


class Recorder:
    """Push-to-start / push-to-stop recorder. `level` is a 0..1 meter value for the UI."""

    def __init__(self):
        self._chunks: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self.level = 0.0

    def _cb(self, indata, frames, time_info, status):
        mono = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(mono)
        self.level = min(1.0, float(np.sqrt(np.mean(mono**2))) * 12)

    def start(self) -> None:
        self._chunks = []
        self._stream = sd.InputStream(samplerate=REC_RATE, channels=1, dtype="float32", callback=self._cb)
        self._stream.start()

    def stop(self) -> np.ndarray:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self.level = 0.0
        with self._lock:
            return np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)

    @property
    def seconds(self) -> float:
        with self._lock:
            return sum(len(c) for c in self._chunks) / REC_RATE
