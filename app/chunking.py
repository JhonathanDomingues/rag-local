"""Divisão de documentos em trechos (chunks) com sobreposição."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Chunk:
    doc: str
    index: int
    text: str


def chunk_text(doc: str, text: str, max_words: int = 80, overlap: int = 15) -> list[Chunk]:
    """Quebra por parágrafo; parágrafos longos viram janelas com sobreposição."""
    if overlap >= max_words:
        raise ValueError("overlap deve ser menor que max_words")

    chunks: list[Chunk] = []
    for paragraph in (p.strip() for p in re.split(r"\n\s*\n", text)):
        if not paragraph:
            continue
        words = paragraph.split()
        if len(words) <= max_words:
            chunks.append(Chunk(doc, len(chunks), paragraph))
            continue
        step = max_words - overlap
        for start in range(0, len(words), step):
            chunks.append(Chunk(doc, len(chunks), " ".join(words[start : start + max_words])))
            if start + max_words >= len(words):
                break
    return chunks


def load_corpus(directory: str | Path) -> list[Chunk]:
    """Carrega todos os .md de um diretório e devolve os chunks."""
    chunks: list[Chunk] = []
    for path in sorted(Path(directory).glob("*.md")):
        chunks.extend(chunk_text(path.stem, path.read_text(encoding="utf-8")))
    return chunks
