"""
Integración con Voicebox (Qwen3-TTS) para generación de audio.
Reutiliza la misma API y configuración que AXL_VIDEOS_VERTICAL sin modificarlo.
"""
import json as _json
import time
from io import BytesIO

import requests
from pydub import AudioSegment

from config import (
    VOICEBOX_URL,
    VOICEBOX_DEFAULT_PROFILE_ID,
    VOICEBOX_MAX_CHUNK_CHARS,
    VOICEBOX_CROSSFADE_MS,
    VOICEBOX_NORMALIZE,
    AUDIO_SAMPLE_RATE,
    SILENCE_BETWEEN_SEGMENTS_MS,
    MAX_RETRIES_PER_SEGMENT,
    MAX_CONSECUTIVE_FAILURES,
    POLL_INTERVAL_SEC,
    POLL_TIMEOUT_SEC,
)


def _obtener_profile_id_por_nombre(nombre: str) -> str | None:
    """Busca un profile_id por nombre en Voicebox."""
    try:
        resp = requests.get(f"{VOICEBOX_URL}/profiles", timeout=10)
        if resp.status_code == 200:
            profiles = resp.json()
            for p in profiles:
                if nombre.lower() in p.get("name", "").lower():
                    return p.get("id")
    except Exception:
        pass
    return None


def generar_segmento_voicebox(
    texto: str,
    profile_id: str = VOICEBOX_DEFAULT_PROFILE_ID,
    segment_label: str = "",
) -> AudioSegment:
    """Genera un segmento de audio con Voicebox.

    Flujo asíncrono (igual que AXL_VIDEOS_VERTICAL):
    1. POST /generate -> devuelve {id, status: 'generating'}
    2. GET /generate/{id}/status -> poll hasta status == 'completed'
    3. GET /audio/{id} -> devuelve audio raw
    """
    attempts = 0
    consecutive_failures = 0

    while attempts < MAX_RETRIES_PER_SEGMENT and consecutive_failures < MAX_CONSECUTIVE_FAILURES:
        attempts += 1

        try:
            payload = {
                "profile_id": profile_id,
                "text": texto,
                "language": "es",
                "engine": "qwen",
                "max_chunk_chars": VOICEBOX_MAX_CHUNK_CHARS,
                "crossfade_ms": VOICEBOX_CROSSFADE_MS,
                "normalize": VOICEBOX_NORMALIZE,
            }

            # Paso 1: POST /generate
            resp = requests.post(f"{VOICEBOX_URL}/generate", json=payload, timeout=120)

            if resp.status_code != 200:
                print(f"    [Error] POST /generate -> HTTP {resp.status_code}: {resp.text[:100]}")
                consecutive_failures += 1
                time.sleep(2)
                continue

            gen_data = resp.json()
            gen_id = gen_data.get("id")

            if not gen_id:
                print(f"    [Error] POST /generate no devolvió 'id': {gen_data}")
                consecutive_failures += 1
                time.sleep(2)
                continue

            # Paso 2: Polling de status
            waited = 0
            while waited < POLL_TIMEOUT_SEC:
                time.sleep(POLL_INTERVAL_SEC)
                waited += POLL_INTERVAL_SEC

                try:
                    status_resp = requests.get(
                        f"{VOICEBOX_URL}/generate/{gen_id}/status", timeout=10
                    )
                    if status_resp.status_code == 200:
                        text = status_resp.text.strip()
                        if text.startswith("data:"):
                            text = text[5:].strip()

                        try:
                            status_data = _json.loads(text)
                            status = status_data.get("status", "unknown")
                            dur = status_data.get("duration", 0)

                            if waited % 15 == 0:
                                print(f"    [Voicebox] {segment_label} Status: {status} ({waited}s, dur: {dur:.2f}s)")

                            if status == "completed":
                                break
                            elif status in ("failed", "error"):
                                err = status_data.get("error", "unknown")
                                raise RuntimeError(f"Voicebox falló: {err}")
                        except _json.JSONDecodeError:
                            pass

                    # Fallback: GET /history/{id}
                    hist_resp = requests.get(f"{VOICEBOX_URL}/history/{gen_id}", timeout=10)
                    if hist_resp.status_code == 200:
                        hist_data = hist_resp.json()
                        status = hist_data.get("status", "unknown")
                        audio_path = hist_data.get("audio_path", "")

                        if status == "completed" and audio_path:
                            break

                except RuntimeError:
                    raise
                except Exception as e:
                    if waited % 15 == 0:
                        print(f"    [Warning] Error en polling: {e}")

            if waited >= POLL_TIMEOUT_SEC:
                print(f"    [Error] Timeout esperando generación ({POLL_TIMEOUT_SEC}s)")
                consecutive_failures += 1
                time.sleep(2)
                continue

            # Paso 3: GET /audio/{id}
            audio_resp = requests.get(f"{VOICEBOX_URL}/audio/{gen_id}", timeout=30)

            if audio_resp.status_code == 200 and len(audio_resp.content) > 100:
                audio_buffer = BytesIO(audio_resp.content)

                try:
                    segment_audio = AudioSegment.from_wav(audio_buffer)
                except Exception:
                    audio_buffer.seek(0)
                    segment_audio = AudioSegment.from_mp3(audio_buffer)

                segment_audio = segment_audio.set_frame_rate(AUDIO_SAMPLE_RATE)
                return segment_audio
            else:
                print(f"    [Error] GET /audio/{gen_id} -> HTTP {audio_resp.status_code}")
                consecutive_failures += 1
                time.sleep(2)

        except requests.exceptions.Timeout:
            consecutive_failures += 1
            print(f"    [Timeout] Intento {attempts}/{MAX_RETRIES_PER_SEGMENT}")
            time.sleep(2)

        except RuntimeError:
            raise

        except Exception as e:
            consecutive_failures += 1
            print(f"    [Error] {e.__class__.__name__}: {str(e)[:100]}")
            time.sleep(2)

    raise RuntimeError(f"No se pudo generar audio después de {attempts} intentos")


def generar_audio_capitulo(
    segments: list[str],
    profile_id: str = VOICEBOX_DEFAULT_PROFILE_ID,
    chapter_label: str = "",
    on_progress: callable = None,
) -> AudioSegment:
    """Genera el audio completo de un capítulo uniendo todos sus segmentos.

    Args:
        segments: Lista de segmentos de texto.
        profile_id: ID del perfil de voz en Voicebox.
        chapter_label: Etiqueta para logs (ej: "Capítulo 3").
        on_progress: Callback(seg_idx, total_segs) para reportar progreso.

    Returns:
        AudioSegment con el audio completo del capítulo.
    """
    audio_final = None
    total_segs = len(segments)

    for seg_idx, segmento in enumerate(segments):
        label = f"{chapter_label} - Segmento {seg_idx + 1}/{total_segs}"
        print(f"  [Voicebox] Generando {label} ({len(segmento)} chars)...")

        segment_audio = generar_segmento_voicebox(segmento, profile_id, label)

        if audio_final is None:
            audio_final = segment_audio
        else:
            silence = AudioSegment.silent(
                duration=SILENCE_BETWEEN_SEGMENTS_MS,
                frame_rate=AUDIO_SAMPLE_RATE,
            )
            audio_final = audio_final + silence + segment_audio

        if on_progress:
            on_progress(seg_idx + 1, total_segs)

        print(f"    [OK] {label} ({len(segment_audio)} ms)")

    if audio_final is None:
        audio_final = AudioSegment.silent(duration=100, frame_rate=AUDIO_SAMPLE_RATE)

    print(f"  [Voicebox] {chapter_label} completo ({len(audio_final)} ms)")
    return audio_final
