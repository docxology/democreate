"""Kokoro neural-TTS support: model paths, downloads, and synthesis helpers.

Split out of :mod:`democreate.narration.tts` (agent refactoring lane); the
public surface remains importable from :mod:`democreate.narration.tts`.

Downloads are pinned to the published v1.0 release assets and verified against
their SHA-256 digests before they are published into the cache. The digests come
from the upstream release ``thewh1teagle/kokoro-onnx`` tag ``model-files-v1.0``
(``https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0``)
and were reconfirmed by downloading the assets on 2026-12-23.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .._logging import get_logger
from ..errors import BackendUnavailableError

logger = get_logger(__name__)

# Kokoro neural TTS defaults. The model + voices files are large (~340 MB) and
# are NOT bundled or pip-installed; they are resolved from env vars or a cache
# dir (see :func:`_kokoro_model_paths`). 24 kHz is Kokoro's native output rate.
_KOKORO_DEFAULT_VOICE = "af_heart"  # warm US-English female; see Kokoro voice list
_KOKORO_MODEL_NAMES = ("kokoro-v1.0.onnx", "kokoro-v0.19.onnx", "kokoro.onnx")
_KOKORO_VOICES_NAMES = ("voices-v1.0.bin", "voices.bin", "voices-v1.0.json")


_KOKORO_RELEASE = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
)
_KOKORO_MODEL_URL = f"{_KOKORO_RELEASE}/kokoro-v1.0.onnx"
_KOKORO_VOICES_URL = f"{_KOKORO_RELEASE}/voices-v1.0.bin"
_KOKORO_MODEL_SHA256 = "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
_KOKORO_VOICES_SHA256 = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"


def _download_kokoro_asset(
    url: str, destination: Path, *, expected_sha256: str
) -> None:
    """Download, verify and publish an asset without caching failures.

    The transfer is streamed to a same-directory temporary file while its SHA-256
    digest is computed. Only a matching digest is published (atomically, refusing
    to replace an existing name); a mismatch deletes the temporary file and raises
    :class:`~democreate.errors.BackendUnavailableError`.
    """
    import hashlib
    import urllib.request
    from urllib.error import ContentTooShortError

    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, prefix=".kokoro-", suffix=".part", delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            headers = response.headers
            declared = headers.get("Content-Length")
            received = 0
            with temporary.open("wb") as out:
                while chunk := response.read(1 << 20):
                    received += len(chunk)
                    digest.update(chunk)
                    out.write(chunk)
        if declared is not None and received != int(declared):
            raise ContentTooShortError(
                f"incomplete transfer for {destination.name}: "
                f"received {received} of {declared} bytes",
                (url, headers),
            )
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise BackendUnavailableError(
                f"kokoro asset {destination.name!r}: expected SHA-256 "
                f"{expected_sha256}, got {actual}"
            )
        logger.info("verifying %s: sha256=%s", destination.name, actual)
        # A same-directory link publishes atomically and refuses an existing name.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

def fetch_kokoro_model(  # pragma: no cover - network + large (~340 MB) download
    dest: Path | None = None,
) -> tuple[Path, Path]:
    """Download the Kokoro model + voices into the cache dir if absent.

    This is an explicit, opt-in network operation (never run on the default path).
    Existing files are preserved. Failed transfers never occupy the cache name;
    each download is checked against the pinned SHA-256 digest for its upstream
    v1.0 release asset before it is published (see the module docstring).

    Args:
        dest: Target directory; defaults to :func:`_kokoro_cache_dir`.

    Returns:
        ``(model_path, voices_path)``.
    """

    dest = Path(dest) if dest is not None else _kokoro_cache_dir()
    dest.mkdir(parents=True, exist_ok=True)
    model = dest / "kokoro-v1.0.onnx"
    voices = dest / "voices-v1.0.bin"
    if not voices.exists():
        logger.info("downloading Kokoro voices → %s", voices)
        _download_kokoro_asset(
            _KOKORO_VOICES_URL, voices, expected_sha256=_KOKORO_VOICES_SHA256
        )
    if not model.exists():
        logger.info("downloading Kokoro model (~310 MB) → %s", model)
        _download_kokoro_asset(
            _KOKORO_MODEL_URL, model, expected_sha256=_KOKORO_MODEL_SHA256
        )
    return model, voices


def _kokoro_synth_segment(engine, text, *, voice, speed, lang):  # pragma: no cover - model
    """Synthesize a segment, retrying multiword failures at smaller word bounds.

    Character splitting is a heuristic, not a phoneme-token bound. Backend
    failures on a single word propagate; arbitrary text is not guaranteed to
    be pronounceable or supported by the model.
    """
    import numpy as np

    try:
        return engine.create(text, voice=voice, speed=speed, lang=lang)
    except Exception:
        words = text.split()
        if len(words) <= 1:
            raise
        mid = len(words) // 2
        left, rate = _kokoro_synth_segment(
            engine, " ".join(words[:mid]), voice=voice, speed=speed, lang=lang
        )
        right, _ = _kokoro_synth_segment(
            engine, " ".join(words[mid:]), voice=voice, speed=speed, lang=lang
        )
        return np.concatenate([left, right]), rate


def _split_for_tts(text: str, *, max_chars: int = 250) -> list[str]:
    """Split text on sentence/word bounds using a soft character target.

    Individual words may exceed ``max_chars``. Character counts do not bound
    phoneme expansion, so this is not a model-token-limit guarantee.
    """
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return [clean] if clean else []

    # Sentence-ish split that keeps the terminator attached.
    import re

    sentences = re.findall(r"[^.!?]+[.!?]?", clean)
    segments: list[str] = []
    cur = ""
    for sentence in (s.strip() for s in sentences if s.strip()):
        if len(sentence) > max_chars:  # a single overlong sentence → split on words
            if cur:
                segments.append(cur)
                cur = ""
            word_cur = ""
            for word in sentence.split():
                if word_cur and len(word_cur) + 1 + len(word) > max_chars:
                    segments.append(word_cur)
                    word_cur = word
                else:
                    word_cur = f"{word_cur} {word}".strip()
            if word_cur:
                cur = word_cur
        elif cur and len(cur) + 1 + len(sentence) > max_chars:
            segments.append(cur)
            cur = sentence
        else:
            cur = f"{cur} {sentence}".strip()
    if cur:
        segments.append(cur)
    return segments


def _kokoro_cache_dir() -> Path:
    """Return the directory Kokoro model files are looked for in.

    Honors ``DEMOCREATE_KOKORO_DIR``; defaults to ``~/.cache/democreate/kokoro``.
    """
    override = os.environ.get("DEMOCREATE_KOKORO_DIR")
    if override:
        return Path(override)
    return Path.home() / ".cache" / "democreate" / "kokoro"


def _kokoro_model_paths() -> tuple[Path, Path] | None:
    """Resolve ``(model_path, voices_path)`` for Kokoro, or ``None`` if absent.

    Resolution order: the explicit ``KOKORO_MODEL_PATH`` + ``KOKORO_VOICES_PATH``
    env vars, then the first known filename present in :func:`_kokoro_cache_dir`.
    Returns ``None`` (rather than raising) so callers can decide how to report it.
    """
    env_model = os.environ.get("KOKORO_MODEL_PATH")
    env_voices = os.environ.get("KOKORO_VOICES_PATH")
    if env_model and env_voices:
        model, voices = Path(env_model), Path(env_voices)
        return (model, voices) if model.exists() and voices.exists() else None

    cache = _kokoro_cache_dir()
    found_model = next(
        (cache / n for n in _KOKORO_MODEL_NAMES if (cache / n).exists()), None
    )
    found_voices = next(
        (cache / n for n in _KOKORO_VOICES_NAMES if (cache / n).exists()), None
    )
    if found_model is not None and found_voices is not None:
        return found_model, found_voices
    return None
