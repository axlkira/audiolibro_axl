"""
Gestor de proyectos: maneja el estado de cada audiolibro, progreso y resume.
Cada proyecto es un libro PDF convertido a audiolibro.
"""
import json
import time
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Optional

from config import PROJECTS_DIR


@dataclass
class ChapterProgress:
    index: int
    title: str
    total_segments: int
    completed_segments: int
    audio_path: str | None
    status: str  # "pending", "in_progress", "completed", "error"


@dataclass
class ProjectState:
    project_id: str
    book_title: str
    pdf_filename: str
    total_pages: int
    total_chars: int
    chapters: list[dict]
    status: str  # "pending", "processing", "completed", "error"
    created_at: float
    updated_at: float
    current_chapter: int
    final_audio_path: str | None


def create_project(project_id: str, book_title: str, pdf_filename: str,
                   total_pages: int, total_chars: int, chapters: list[dict]) -> ProjectState:
    """Crea un nuevo proyecto con estado inicial."""
    now = time.time()
    state = ProjectState(
        project_id=project_id,
        book_title=book_title,
        pdf_filename=pdf_filename,
        total_pages=total_pages,
        total_chars=total_chars,
        chapters=chapters,
        status="pending",
        created_at=now,
        updated_at=now,
        current_chapter=0,
        final_audio_path=None,
    )
    save_state(state)
    return state


def get_project_dir(project_id: str) -> Path:
    """Devuelve el directorio de un proyecto."""
    return PROJECTS_DIR / project_id


def get_state_path(project_id: str) -> Path:
    """Devuelve la ruta al archivo de estado JSON."""
    return get_project_dir(project_id) / "state.json"


def load_state(project_id: str) -> Optional[ProjectState]:
    """Carga el estado de un proyecto desde JSON."""
    state_path = get_state_path(project_id)
    if not state_path.exists():
        return None
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return ProjectState(**data)


def save_state(state: ProjectState):
    """Guarda el estado del proyecto en JSON."""
    state.updated_at = time.time()
    state_path = get_state_path(state.project_id)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(asdict(state), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def update_chapter_progress(project_id: str, chapter_idx: int,
                            completed_segments: int, total_segments: int,
                            audio_path: str | None, status: str):
    """Actualiza el progreso de un capítulo específico."""
    state = load_state(project_id)
    if state is None:
        return

    if chapter_idx < len(state.chapters):
        state.chapters[chapter_idx]["completed_segments"] = completed_segments
        state.chapters[chapter_idx]["total_segments"] = total_segments
        state.chapters[chapter_idx]["audio_path"] = audio_path
        state.chapters[chapter_idx]["status"] = status

    save_state(state)


def get_resume_point(project_id: str) -> tuple[int, int]:
    """Determina desde dónde continuar al reanudar un proyecto.

    Returns:
        (chapter_idx, segment_idx) desde donde continuar.
    """
    state = load_state(project_id)
    if state is None:
        return (0, 0)

    for ch_idx, ch in enumerate(state.chapters):
        if ch["status"] != "completed":
            return (ch_idx, ch.get("completed_segments", 0))

    # Todo completado
    return (-1, -1)


def is_project_complete(project_id: str) -> bool:
    """Verifica si todos los capítulos están completos."""
    state = load_state(project_id)
    if state is None:
        return False
    return all(ch["status"] == "completed" for ch in state.chapters)


def list_projects() -> list[dict]:
    """Lista todos los proyectos con su estado resumido."""
    projects = []
    if not PROJECTS_DIR.exists():
        return projects

    for d in sorted(PROJECTS_DIR.iterdir()):
        if not d.is_dir():
            continue
        state_path = d / "state.json"
        if not state_path.exists():
            continue
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            total_ch = len(data.get("chapters", []))
            completed_ch = sum(
                1 for ch in data.get("chapters", []) if ch.get("status") == "completed"
            )
            projects.append({
                "project_id": data["project_id"],
                "book_title": data["book_title"],
                "status": data["status"],
                "progress": f"{completed_ch}/{total_ch}",
                "total_pages": data["total_pages"],
                "has_final_audio": data.get("final_audio_path") is not None,
                "updated_at": data["updated_at"],
            })
        except Exception:
            continue

    return projects
