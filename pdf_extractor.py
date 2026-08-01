"""
Extractor de PDF: convierte un PDF en texto estructurado por capítulos.
Usa PyMuPDF (fitz) para extracción rápida y eficiente.
"""
import re
import fitz  # PyMuPDF
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Chapter:
    index: int
    title: str
    pages: list[int] = field(default_factory=list)
    text: str = ""
    char_count: int = 0


@dataclass
class BookContent:
    title: str
    total_pages: int
    chapters: list[Chapter] = field(default_factory=list)
    total_chars: int = 0


# Patrones comunes de capítulos en español e inglés
CHAPTER_PATTERNS = [
    re.compile(r'^\s*cap[ií]tulo\s+(\d+|[IVXLCDM]+)', re.IGNORECASE),
    re.compile(r'^\s*chapter\s+(\d+|[IVXLCDM]+)', re.IGNORECASE),
    re.compile(r'^\s*(\d+)\s*[\.]\s*$'),  # "1." solo en una línea
    re.compile(r'^\s*parte\s+(\d+|[IVXLCDM]+)', re.IGNORECASE),
    re.compile(r'^\s*part\s+(\d+|[IVXLCDM]+)', re.IGNORECASE),
]


def _is_chapter_heading(line: str) -> Optional[re.Match]:
    """Verifica si una línea parece un encabezado de capítulo."""
    line = line.strip()
    if not line or len(line) > 100:
        return None
    for pattern in CHAPTER_PATTERNS:
        m = pattern.match(line)
        if m:
            return m
    return None


def _clean_text(text: str) -> str:
    """Limpia el texto extraído del PDF."""
    # Eliminar saltos de línea excesivos dentro de párrafos
    text = re.sub(r'-\n', '', text)  # Unir palabras cortadas con guión
    # Normalizar espacios
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Eliminar caracteres de control
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    return text.strip()


def extract_pdf(pdf_path: str, max_pages: int = 2000) -> BookContent:
    """Extrae texto de un PDF y lo estructura en capítulos.

    Args:
        pdf_path: Ruta al archivo PDF.
        max_pages: Límite de páginas a procesar.

    Returns:
        BookContent con la estructura del libro.
    """
    pdf_path = Path(pdf_path)
    doc = fitz.open(str(pdf_path))
    total_pages = min(len(doc), max_pages)

    # Título del libro: nombre del archivo sin extensión
    book_title = pdf_path.stem

    # Extraer texto de todas las páginas
    pages_text = []
    for page_num in range(total_pages):
        page = doc[page_num]
        text = page.get_text("text")
        pages_text.append(text)
    doc.close()

    # Detectar capítulos
    chapters = []
    current_chapter = Chapter(index=0, title="Inicio", pages=[], text="")
    chapter_idx = 0

    for page_num, text in enumerate(pages_text):
        lines = text.split('\n')
        for line in lines:
            match = _is_chapter_heading(line)
            if match:
                # Guardar capítulo anterior si tiene contenido
                if current_chapter.text.strip():
                    current_chapter.text = _clean_text(current_chapter.text)
                    current_chapter.char_count = len(current_chapter.text)
                    chapters.append(current_chapter)

                # Iniciar nuevo capítulo
                chapter_idx += 1
                current_chapter = Chapter(
                    index=chapter_idx,
                    title=line.strip(),
                    pages=[page_num],
                    text="",
                )
            else:
                current_chapter.pages.append(page_num)
                current_chapter.text += line + "\n"

    # Último capítulo
    if current_chapter.text.strip():
        current_chapter.text = _clean_text(current_chapter.text)
        current_chapter.char_count = len(current_chapter.text)
        chapters.append(current_chapter)

    # Si no se detectaron capítulos, crear uno solo con todo el contenido
    if not chapters:
        full_text = "\n".join(pages_text)
        full_text = _clean_text(full_text)
        chapters = [Chapter(
            index=0,
            title="Libro completo",
            pages=list(range(total_pages)),
            text=full_text,
            char_count=len(full_text),
        )]

    total_chars = sum(ch.char_count for ch in chapters)

    return BookContent(
        title=book_title,
        total_pages=total_pages,
        chapters=chapters,
        total_chars=total_chars,
    )


def split_chapter_into_segments(chapter: Chapter, max_chars: int = 800) -> list[str]:
    """Divide un capítulo en segmentos de texto aptos para TTS.

    Usa la misma lógica que _split_text_smart de AXL_VIDEOS_VERTICAL:
    divide por oraciones, luego por palabras si es necesario.
    """
    text = chapter.text
    if len(text) <= max_chars:
        return [text] if text.strip() else []

    segments = []
    current = ""

    # Dividir por oraciones
    sentences = re.split(r'(?<=[.!?¿¡\n])', text)

    for sentence in sentences:
        if len(current) + len(sentence) <= max_chars:
            current += sentence
        else:
            if current.strip():
                segments.append(current.strip())
            if len(sentence) <= max_chars:
                current = sentence
            else:
                # Dividir por palabras si una oración es muy larga
                words = sentence.split()
                buffer = ""
                for word in words:
                    if len(buffer) + len(word) + 1 <= max_chars:
                        buffer = f"{buffer} {word}" if buffer else word
                    else:
                        if buffer.strip():
                            segments.append(buffer.strip())
                        buffer = word
                current = buffer

    if current.strip():
        segments.append(current.strip())

    return [s for s in segments if s]
