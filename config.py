"""
Configuración centralizada para Audiolibro AXL.
Reutiliza Voicebox (Qwen3-TTS) local para generación de voz.
"""
import os
from pathlib import Path

# ─── Rutas base ───────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
PROJECTS_DIR = BASE_DIR / "projects"
PROJECTS_DIR.mkdir(exist_ok=True)

# ─── Voicebox API (servicio local TTS - Qwen3-TTS) ────────────────────────────
# Misma config que AXL_VIDEOS_VERTICAL para no romper nada
VOICEBOX_URL = os.environ.get("VOICEBOX_URL", "http://127.0.0.1:17493")
VOICEBOX_DEFAULT_PROFILE_ID = os.environ.get(
    "VOICEBOX_PROFILE_ID", "59fd296b-5b90-4869-925f-ea300e291891"
)
VOICEBOX_MAX_CHUNK_CHARS = 800
VOICEBOX_CROSSFADE_MS = 50
VOICEBOX_NORMALIZE = True

# ─── Audio ────────────────────────────────────────────────────────────────────
AUDIO_SAMPLE_RATE = 24000
SILENCE_BETWEEN_SEGMENTS_MS = 200  # Pausa más larga entre segmentos de texto
SILENCE_BETWEEN_CHAPTERS_MS = 800  # Pausa clara entre capítulos
AUDIO_FORMAT = "mp3"
AUDIO_BITRATE = "192k"

# ─── PDF ──────────────────────────────────────────────────────────────────────
PDF_MAX_PAGES = 2000  # Límite de seguridad

# ─── Procesamiento ────────────────────────────────────────────────────────────
MAX_RETRIES_PER_SEGMENT = 3
MAX_CONSECUTIVE_FAILURES = 2
POLL_INTERVAL_SEC = 5
POLL_TIMEOUT_SEC = 300  # 5 min por segmento
