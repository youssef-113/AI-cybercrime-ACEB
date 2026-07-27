from __future__ import annotations

import io
import logging
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from arabic_utils import detect_language, normalize_arabic_text
from models import OCRResult

logger = logging.getLogger("ocr.engine")

SURYA_AVAILABLE = False
try:
    from surya.model.detection.model import load_model as load_det_model
    from surya.model.detection.model import load_processor as load_det_processor
    from surya.model.recognition.model import load_model as load_rec_model
    from surya.model.recognition.processor import load_processor as load_rec_processor
    from surya.ocr import run_ocr

    SURYA_AVAILABLE = True
except ImportError as e:
    logger.warning("surya-ocr not fully available: %s", e)

try:
    from preprocessing import PreprocessingConfig, adaptive_preprocess, preprocess_image
except Exception:
    PreprocessingConfig = None
    adaptive_preprocess = None
    preprocess_image = None


class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreakerConfig:
    failure_threshold: int = 5
    recovery_timeout: float = 60.0
    half_open_max_attempts: int = 2


@dataclass
class SuryaModelBundle:
    det_model: Any = None
    det_processor: Any = None
    rec_model: Any = None
    rec_processor: Any = None
    version: str = "1.0"
    loaded_at: float = 0.0


class SuryaOCREngine:
    def __init__(self):
        self._models: List[SuryaModelBundle] = []
        self._active_version: str = "1.0"
        self._initialized = False
        self._warm = False

        self._circuit = CircuitState.CLOSED
        self._circuit_failures = 0
        self._circuit_config = CircuitBreakerConfig()
        self._circuit_opened_at: float = 0.0
        self._half_open_attempts = 0

        self._metrics: Dict[str, Any] = {
            "total_requests": 0,
            "total_chars": 0,
            "avg_confidence": 0.0,
            "avg_latency_ms": 0.0,
            "errors": 0,
            "_conf_sum": 0.0,
            "_latency_sum": 0.0,
            "circuit_state": CircuitState.CLOSED.value,
        }

    def initialize(self) -> None:
        if self._initialized:
            return
        if not SURYA_AVAILABLE:
            logger.error("Cannot initialize \u2014 surya-ocr not fully available")
            return
        logger.info("Loading Surya OCR models \u2026")
        bundle = self._load_model_bundle(version="1.0")
        if bundle is not None:
            self._models.append(bundle)
            self._initialized = True
            logger.info("Surya OCR models loaded in %.1fs", time.perf_counter() - bundle.loaded_at)

    def _load_model_bundle(self, version: str = "1.0") -> Optional[SuryaModelBundle]:
        t0 = time.perf_counter()
        try:
            bundle = SuryaModelBundle(
                det_model=load_det_model(),
                det_processor=load_det_processor(),
                rec_model=load_rec_model(),
                rec_processor=load_rec_processor(),
                version=version,
                loaded_at=time.perf_counter(),
            )
            logger.info("Model bundle %s loaded in %.1fs", version, time.perf_counter() - t0)
            return bundle
        except Exception as exc:
            logger.error("Failed to load model bundle %s: %s", version, exc)
            return None

    def _active_bundle(self) -> Optional[SuryaModelBundle]:
        for b in self._models:
            if b.version == self._active_version:
                return b
        return self._models[0] if self._models else None

    def warmup(self) -> bool:
        if self._warm:
            return True
        if not self._initialized:
            self.initialize()
        bundle = self._active_bundle()
        if bundle is None:
            return False
        try:
            dummy = Image.new("RGB", (100, 50), color="white")
            run_ocr(
                [dummy], [["ar", "en"]],
                bundle.det_model, bundle.det_processor,
                bundle.rec_model, bundle.rec_processor,
            )
            self._warm = True
            logger.info("OCR engine warmup complete")
            return True
        except Exception as exc:
            logger.warning("OCR warmup failed: %s", exc)
            return False

    def rollback_model(self) -> bool:
        if len(self._models) <= 1:
            logger.warning("No previous model version to rollback to")
            return False
        current_idx = -1
        for i, b in enumerate(self._models):
            if b.version == self._active_version:
                current_idx = i
                break
        if current_idx <= 0:
            return False
        self._active_version = self._models[current_idx - 1].version
        logger.info("Rolled back to model version %s", self._active_version)
        return True

    def _check_circuit(self) -> bool:
        if self._circuit == CircuitState.CLOSED:
            return True
        if self._circuit == CircuitState.OPEN:
            if time.perf_counter() - self._circuit_opened_at >= self._circuit_config.recovery_timeout:
                self._circuit = CircuitState.HALF_OPEN
                self._half_open_attempts = 0
                logger.info("Circuit breaker transitioning to HALF_OPEN")
                return True
            return False
        if self._circuit == CircuitState.HALF_OPEN:
            if self._half_open_attempts < self._circuit_config.half_open_max_attempts:
                self._half_open_attempts += 1
                return True
            return False
        return True

    def _record_success(self) -> None:
        self._circuit = CircuitState.CLOSED
        self._circuit_failures = 0
        self._circuit_opened_at = 0.0
        self._half_open_attempts = 0

    def _record_failure(self) -> None:
        self._circuit_failures += 1
        if self._circuit_failures >= self._circuit_config.failure_threshold:
            if self._circuit != CircuitState.OPEN:
                self._circuit = CircuitState.OPEN
                self._circuit_opened_at = time.perf_counter()
                logger.warning("Circuit breaker OPEN after %d failures", self._circuit_failures)

    def extract_text(self, image_bytes: bytes, filename: str = "") -> OCRResult:
        if not self._initialized:
            self.initialize()

        t_start = time.perf_counter()
        self._metrics["total_requests"] += 1

        if not SURYA_AVAILABLE or not self._initialized:
            return OCRResult(text="", confidence=0.0, engine="surya", fallback_triggered=True)

        if not self._check_circuit():
            self._metrics["errors"] += 1
            logger.warning("Circuit breaker OPEN \u2014 rejecting request for %s", filename)
            return OCRResult(text="", confidence=0.0, engine="surya", fallback_triggered=True)

        bundle = self._active_bundle()
        if bundle is None:
            return OCRResult(text="", confidence=0.0, engine="surya", fallback_triggered=True)

        try:
            image = Image.open(io.BytesIO(image_bytes))
            if image.mode == "RGBA":
                image = image.convert("RGB")

            if preprocess_image is not None:
                processed = adaptive_preprocess(image_bytes) if adaptive_preprocess is not None else preprocess_image(image_bytes, target_width=1200)
                if processed is not None and isinstance(processed, np.ndarray) and processed.size > 1:
                    image = Image.fromarray(processed)

            predictions = run_ocr(
                [image], [["ar", "en"]],
                bundle.det_model, bundle.det_processor,
                bundle.rec_model, bundle.rec_processor,
            )

            pred = predictions[0]
            text_lines = pred.text_lines

            blocks: List[Dict[str, Any]] = []
            text_parts: list[str] = []
            confs: list[float] = []

            for line in text_lines:
                t = line.text
                c = line.confidence
                if not t:
                    continue
                confs.append(c)
                norm = normalize_arabic_text(t)
                text_parts.append(norm)
                blocks.append({
                    "text": t,
                    "normalized": norm,
                    "confidence": round(c, 4),
                    "bbox": line.bbox,
                })

            full_text = "\n".join(text_parts)
            avg_conf = sum(confs) / len(confs) if confs else 0.0

            latency_ms = (time.perf_counter() - t_start) * 1000
            n = self._metrics["total_requests"]
            self._metrics["_conf_sum"] += avg_conf
            self._metrics["_latency_sum"] += latency_ms
            self._metrics["avg_confidence"] = self._metrics["_conf_sum"] / n
            self._metrics["avg_latency_ms"] = self._metrics["_latency_sum"] / n
            self._metrics["total_chars"] += len(full_text)

            self._record_success()

            return OCRResult(
                text=full_text,
                confidence=round(avg_conf, 4),
                engine="surya",
                blocks=blocks,
                fallback_triggered=False,
            )

        except Exception as exc:
            self._metrics["errors"] += 1
            self._record_failure()
            logger.exception("Surya OCR failed for %s: %s", filename, exc)
            return OCRResult(text="", confidence=0.0, engine="surya", fallback_triggered=True)

    def get_metrics(self) -> Dict[str, Any]:
        return {
            "total_requests": self._metrics["total_requests"],
            "total_chars": self._metrics["total_chars"],
            "avg_confidence": round(self._metrics["avg_confidence"], 4),
            "avg_latency_ms": round(self._metrics["avg_latency_ms"], 2),
            "errors": self._metrics["errors"],
            "initialized": self._initialized,
            "surya_available": SURYA_AVAILABLE,
            "circuit_state": self._circuit.value,
            "warm": self._warm,
        }


_engine: Optional[SuryaOCREngine] = None


def get_ocr_engine() -> SuryaOCREngine:
    global _engine
    if _engine is None:
        _engine = SuryaOCREngine()
        _engine.initialize()
    return _engine


def reset_ocr_engine() -> None:
    global _engine
    _engine = None
