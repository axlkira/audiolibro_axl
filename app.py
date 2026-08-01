"""
Backend FastAPI para Audiolibro AXL.
Convierte PDFs en audiolibros usando Voicebox (Qwen3-TTS).
"""
import uuid
import shutil
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydub import AudioSegment

from config import (
    PROJECTS_DIR, AUDIO_SAMPLE_RATE, SILENCE_BETWEEN_CHAPTERS_MS,
    SILENCE_BETWEEN_SEGMENTS_MS, AUDIO_BITRATE,
    VOICEBOX_DEFAULT_PROFILE_ID,
)
from pdf_extractor import extract_pdf, split_chapter_into_segments, BookContent
from voicebox_tts import generar_segmento_voicebox
from project_manager import (
    create_project, load_state, save_state, update_chapter_progress,
    get_resume_point, list_projects, get_project_dir,
)

app = FastAPI(title="Audiolibro AXL", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Estado global de procesamiento ───────────────────────────────────────────
_processing = {}  # project_id -> {status, current_chapter, current_segment, total_segments, message}


def _process_audiobook(project_id: str, pdf_path: Path):
    """Procesa un audiolibro completo en background."""
    state = load_state(project_id)
    if state is None:
        return

    project_dir = get_project_dir(project_id)
    chapters_dir = project_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)

    # Extraer PDF
    _processing[project_id] = {
        "status": "extracting_pdf",
        "message": "Extrayendo texto del PDF...",
        "current_chapter": 0,
        "total_chapters": 0,
        "current_segment": 0,
        "total_segments": 0,
    }

    try:
        book = extract_pdf(str(pdf_path))
    except Exception as e:
        _processing[project_id] = {"status": "error", "message": f"Error PDF: {e}"}
        state = load_state(project_id)
        if state:
            state.status = "error"
            save_state(state)
        return

    # Actualizar estado con capítulos reales
    state = load_state(project_id)
    if state is None:
        return

    chapters_data = []
    for ch in book.chapters:
        segs = split_chapter_into_segments(ch, max_chars=800)
        chapters_data.append({
            "index": ch.index,
            "title": ch.title,
            "total_segments": len(segs),
            "completed_segments": 0,
            "audio_path": None,
            "status": "pending",
            "char_count": ch.char_count,
        })

    state.chapters = chapters_data
    state.total_pages = book.total_pages
    state.total_chars = book.total_chars
    state.status = "processing"
    save_state(state)

    # Determinar punto de resume
    start_chapter, start_segment = get_resume_point(project_id)
    if start_chapter == -1:
        # Ya estaba completo, solo hacer merge final
        _processing[project_id] = {
            "status": "merging",
            "message": "Todos los capítulos completos, generando audio final...",
        }
        _merge_final_audio(project_id, book)
        _processing[project_id] = {
            "status": "completed",
            "message": "Audiolibro completado!",
        }
        return

    total_chapters = len(book.chapters)

    for ch_idx in range(start_chapter, total_chapters):
        chapter = book.chapters[ch_idx]
        segments = split_chapter_into_segments(chapter, max_chars=800)

        if not segments:
            update_chapter_progress(project_id, ch_idx, 0, 0, None, "completed")
            continue

        # Si es el capítulo de resume, saltar segmentos ya completados
        seg_start = start_segment if ch_idx == start_chapter else 0

        chapter_audio = None
        completed = seg_start

        # Cargar audio parcial si estamos resumiendo
        if seg_start > 0:
            partial_path = chapters_dir / f"chapter_{ch_idx:03d}_partial.mp3"
            if partial_path.exists():
                chapter_audio = AudioSegment.from_mp3(str(partial_path))

        _processing[project_id] = {
            "status": "generating",
            "message": f"Capítulo {ch_idx + 1}/{total_chapters}: {chapter.title}",
            "current_chapter": ch_idx + 1,
            "total_chapters": total_chapters,
            "current_segment": seg_start,
            "total_segments": len(segments),
        }

        update_chapter_progress(project_id, ch_idx, seg_start, len(segments), None, "in_progress")

        try:
            for seg_idx in range(seg_start, len(segments)):
                segmento = segments[seg_idx]

                seg_label = f"Cap {ch_idx + 1} Seg {seg_idx + 1}"
                seg_audio = generar_segmento_voicebox(
                    segmento, VOICEBOX_DEFAULT_PROFILE_ID, seg_label
                )

                if chapter_audio is None:
                    chapter_audio = seg_audio
                else:
                    silence = AudioSegment.silent(
                        duration=SILENCE_BETWEEN_SEGMENTS_MS,
                        frame_rate=AUDIO_SAMPLE_RATE,
                    )
                    chapter_audio = chapter_audio + silence + seg_audio

                completed = seg_idx + 1
                update_chapter_progress(project_id, ch_idx, completed, len(segments), None, "in_progress")

                # Guardar parcial cada 5 segmentos (para resume robusto)
                if completed % 5 == 0 or completed == len(segments):
                    partial_path = chapters_dir / f"chapter_{ch_idx:03d}_partial.mp3"
                    chapter_audio.export(str(partial_path), format="mp3", bitrate=AUDIO_BITRATE)

            # Capítulo completo: guardar audio final
            chapter_path = chapters_dir / f"chapter_{ch_idx:03d}.mp3"
            chapter_audio.export(str(chapter_path), format="mp3", bitrate=AUDIO_BITRATE)

            # Limpiar parcial
            partial_path = chapters_dir / f"chapter_{ch_idx:03d}_partial.mp3"
            if partial_path.exists():
                partial_path.unlink()

            update_chapter_progress(
                project_id, ch_idx, len(segments), len(segments),
                str(chapter_path), "completed"
            )
            print(f"  [OK] Capítulo {ch_idx + 1} completado: {chapter_path.name}")

        except Exception as e:
            print(f"  [ERROR] Capítulo {ch_idx + 1}: {e}")
            update_chapter_progress(project_id, ch_idx, completed, len(segments), None, "error")
            _processing[project_id] = {
                "status": "error",
                "message": f"Error en capítulo {ch_idx + 1}: {e}",
            }
            state = load_state(project_id)
            if state:
                state.status = "error"
                save_state(state)
            return

        # Reset start_segment después del primer capítulo
        start_segment = 0

    # Merge final
    _processing[project_id] = {
        "status": "merging",
        "message": "Uniendo todos los capítulos...",
    }
    _merge_final_audio(project_id, book)

    state = load_state(project_id)
    if state:
        state.status = "completed"
        save_state(state)

    _processing[project_id] = {
        "status": "completed",
        "message": "Audiolibro completado!",
    }


def _merge_final_audio(project_id: str, book: BookContent):
    """Une todos los capítulos en un único archivo de audio final."""
    project_dir = get_project_dir(project_id)
    chapters_dir = project_dir / "chapters"

    state = load_state(project_id)
    if state is None:
        return

    # Merge por capítulos (ya están en archivos separados)
    final_audio = None
    chapter_silence = AudioSegment.silent(
        duration=SILENCE_BETWEEN_CHAPTERS_MS,
        frame_rate=AUDIO_SAMPLE_RATE,
    )

    for ch in state.chapters:
        if ch["status"] != "completed" or not ch["audio_path"]:
            continue

        chapter_path = Path(ch["audio_path"])
        if not chapter_path.exists():
            continue

        ch_audio = AudioSegment.from_mp3(str(chapter_path))

        if final_audio is None:
            final_audio = ch_audio
        else:
            final_audio = final_audio + chapter_silence + ch_audio

    if final_audio is None:
        return

    # Guardar audio final
    final_path = project_dir / f"{book.title}_audiolibro.mp3"
    final_audio.export(str(final_path), format="mp3", bitrate=AUDIO_BITRATE)

    state.final_audio_path = str(final_path)
    save_state(state)
    print(f"  [OK] Audiolibro final: {final_path.name} ({len(final_audio) / 1000:.1f}s)")


# ─── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/")
async def index():
    """Sirve el frontend."""
    html_path = Path(__file__).parent / "static" / "index.html"
    if html_path.exists():
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Frontend no encontrado</h1>", status_code=404)


@app.get("/api/projects")
async def get_projects():
    """Lista todos los proyectos."""
    return JSONResponse(list_projects())


@app.get("/api/status/{project_id}")
async def get_status(project_id: str):
    """Estado detallado de un proyecto."""
    state = load_state(project_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    proc = _processing.get(project_id, {})

    total_segs = sum(ch.get("total_segments", 0) for ch in state.chapters)
    completed_segs = sum(ch.get("completed_segments", 0) for ch in state.chapters)
    total_chapters = len(state.chapters)
    completed_chapters = sum(1 for ch in state.chapters if ch.get("status") == "completed")

    return JSONResponse({
        "project_id": state.project_id,
        "book_title": state.book_title,
        "status": proc.get("status", state.status),
        "message": proc.get("message", ""),
        "total_pages": state.total_pages,
        "total_chars": state.total_chars,
        "total_chapters": total_chapters,
        "completed_chapters": completed_chapters,
        "total_segments": total_segs,
        "completed_segments": completed_segs,
        "progress_percent": round((completed_segs / total_segs * 100) if total_segs > 0 else 0, 1),
        "current_chapter": proc.get("current_chapter", 0),
        "current_segment": proc.get("current_segment", 0),
        "has_final_audio": state.final_audio_path is not None,
        "chapters": state.chapters,
    })


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    """Sube un PDF y crea un nuevo proyecto."""
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Solo se aceptan archivos PDF")

    project_id = f"book_{uuid.uuid4().hex[:8]}"
    project_dir = get_project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)

    # Guardar PDF
    pdf_path = project_dir / file.filename
    with open(pdf_path, "wb") as f:
        content = await file.read()
        f.write(content)

    # Extracción rápida para metadata
    try:
        book = extract_pdf(str(pdf_path))
    except Exception as e:
        shutil.rmtree(project_dir)
        raise HTTPException(status_code=400, detail=f"Error leyendo PDF: {e}")

    # Crear estado del proyecto
    chapters_data = []
    for ch in book.chapters:
        segs = split_chapter_into_segments(ch, max_chars=800)
        chapters_data.append({
            "index": ch.index,
            "title": ch.title,
            "total_segments": len(segs),
            "completed_segments": 0,
            "audio_path": None,
            "status": "pending",
            "char_count": ch.char_count,
        })

    create_project(
        project_id=project_id,
        book_title=book.title,
        pdf_filename=file.filename,
        total_pages=book.total_pages,
        total_chars=book.total_chars,
        chapters=chapters_data,
    )

    return JSONResponse({
        "project_id": project_id,
        "book_title": book.title,
        "total_pages": book.total_pages,
        "total_chars": book.total_chars,
        "total_chapters": len(chapters_data),
        "total_segments": sum(ch["total_segments"] for ch in chapters_data),
    })


@app.post("/api/start/{project_id}")
async def start_processing(project_id: str, background_tasks: BackgroundTasks):
    """Inicia o reanuda el procesamiento de un audiolibro."""
    state = load_state(project_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    if project_id in _processing and _processing[project_id].get("status") in ("generating", "extracting_pdf", "merging"):
        raise HTTPException(status_code=409, detail="Ya está procesando")

    # Buscar el PDF
    project_dir = get_project_dir(project_id)
    pdf_files = list(project_dir.glob("*.pdf"))
    if not pdf_files:
        raise HTTPException(status_code=404, detail="PDF no encontrado en el proyecto")

    pdf_path = pdf_files[0]

    # Iniciar en background
    background_tasks.add_task(_process_audiobook, project_id, pdf_path)

    return JSONResponse({"project_id": project_id, "message": "Procesamiento iniciado"})


@app.get("/api/download/{project_id}")
async def download_final(project_id: str):
    """Descarga el audiolibro final completo."""
    state = load_state(project_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    if not state.final_audio_path:
        raise HTTPException(status_code=400, detail="El audiolibro aún no está completo")

    final_path = Path(state.final_audio_path)
    if not final_path.exists():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    return FileResponse(
        str(final_path),
        media_type="audio/mpeg",
        filename=final_path.name,
    )


@app.get("/api/download/{project_id}/chapter/{chapter_idx}")
async def download_chapter(project_id: str, chapter_idx: int):
    """Descarga el audio de un capítulo específico."""
    state = load_state(project_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    if chapter_idx < 0 or chapter_idx >= len(state.chapters):
        raise HTTPException(status_code=400, detail="Capítulo inválido")

    ch = state.chapters[chapter_idx]
    if not ch.get("audio_path"):
        raise HTTPException(status_code=400, detail="Capítulo no disponible")

    ch_path = Path(ch["audio_path"])
    if not ch_path.exists():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    return FileResponse(
        str(ch_path),
        media_type="audio/mpeg",
        filename=ch_path.name,
    )


@app.delete("/api/projects/{project_id}")
async def delete_project(project_id: str):
    """Elimina un proyecto completo."""
    project_dir = get_project_dir(project_id)
    if not project_dir.exists():
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")

    if project_id in _processing:
        del _processing[project_id]

    shutil.rmtree(project_dir)
    return JSONResponse({"message": "Proyecto eliminado"})


# ─── Static files ─────────────────────────────────────────────────────────────
static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


if __name__ == "__main__":
    import uvicorn
    print("=" * 50)
    print("  Audiolibro AXL - Servidor")
    print("  http://127.0.0.1:8766")
    print("=" * 50)
    uvicorn.run(app, host="127.0.0.1", port=8766)
