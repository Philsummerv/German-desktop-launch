"""Local German speech-to-text with faster-whisper. The model loads in a background thread."""
from __future__ import annotations

import logging
import threading

import numpy as np

from .config import MODEL_DIR

log = logging.getLogger(__name__)


class Transcriber:
    def __init__(self, model_size: str = "small"):
        self.model_size = model_size
        self._model = None
        self.error: str | None = None
        self._ready = threading.Event()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self.model_size, device="cpu", compute_type="int8", download_root=str(MODEL_DIR)
            )
        except Exception as e:  # missing model offline, etc.
            log.exception("Whisper load failed")
            self.error = str(e)
        finally:
            self._ready.set()

    def transcribe(self, audio16k: np.ndarray) -> tuple[str, float]:
        """Returns (text, confidence 0..1)."""
        self._ready.wait()
        if self._model is None:
            raise RuntimeError(f"Speech model unavailable: {self.error}")
        # No initial prompt (it would nudge Whisper toward "correct" German); VAD only drops silence.
        segments, _info = self._model.transcribe(
            audio16k, language="de", beam_size=5, vad_filter=True, condition_on_previous_text=False
        )
        segs = list(segments)
        text = " ".join(s.text.strip() for s in segs).strip()
        conf = float(np.exp(np.mean([s.avg_logprob for s in segs]))) if segs else 0.0
        return text, conf
