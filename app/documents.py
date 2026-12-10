"""Armazenamento de documentos: exemplos (somente leitura) + documentos enviados pelo usuário."""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .chunking import Chunk, chunk_text

ALLOWED_EXTENSIONS = {".md", ".txt", ".pdf"}


class DocumentError(ValueError):
    """Erro de validação de documento (vira 4xx na API)."""


@dataclass(frozen=True)
class DocumentInfo:
    name: str
    source: str  # "exemplo" ou "enviado"
    chunks: int


def slugify(name: str) -> str:
    name = unicodedata.normalize("NFKD", name.lower())
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", name).strip("_")[:80]


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentError(f"Formato não suportado: {ext or 'sem extensão'}. Use {', '.join(sorted(ALLOWED_EXTENSIONS))}.")
    if ext == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
        except Exception as exc:  # pypdf levanta vários tipos para PDFs corrompidos
            raise DocumentError(f"Não foi possível ler o PDF: {exc}") from exc
        # Cada página vira ao menos um parágrafo para o chunking.
        text = "\n\n".join(p for p in pages if p)
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    if not text.strip():
        raise DocumentError("O documento não tem texto extraível (PDF escaneado precisa de OCR).")
    return text


class DocumentStore:
    """Exemplos ficam em `examples_dir`; envios são salvos como texto em `uploads_dir`."""

    def __init__(self, examples_dir: str | Path, uploads_dir: str | Path) -> None:
        self.examples_dir = Path(examples_dir)
        self.uploads_dir = Path(uploads_dir)

    def _examples(self) -> list[Path]:
        return sorted(self.examples_dir.glob("*.md"))

    def _uploads(self) -> list[Path]:
        return sorted(self.uploads_dir.glob("*.txt")) if self.uploads_dir.is_dir() else []

    def _all(self) -> list[tuple[Path, str]]:
        return [(p, "exemplo") for p in self._examples()] + [(p, "enviado") for p in self._uploads()]

    def load_chunks(self) -> list[Chunk]:
        chunks: list[Chunk] = []
        for path, _ in self._all():
            chunks.extend(chunk_text(path.stem, path.read_text(encoding="utf-8")))
        return chunks

    def list(self) -> list[DocumentInfo]:
        return [
            DocumentInfo(path.stem, source, len(chunk_text(path.stem, path.read_text(encoding="utf-8"))))
            for path, source in self._all()
        ]

    def add(self, filename: str, data: bytes) -> DocumentInfo:
        name = slugify(Path(filename).stem)
        if not name:
            raise DocumentError("Nome de arquivo inválido.")
        if name in {p.stem for p, _ in self._all()}:
            raise DocumentError(f"Já existe um documento chamado '{name}'. Remova-o ou renomeie o arquivo.")
        text = extract_text(filename, data)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        (self.uploads_dir / f"{name}.txt").write_text(text, encoding="utf-8")
        return DocumentInfo(name, "enviado", len(chunk_text(name, text)))

    def delete(self, name: str) -> None:
        path = self.uploads_dir / f"{slugify(name)}.txt"
        if not path.is_file():
            if any(p.stem == name for p in self._examples()):
                raise PermissionError("Documentos de exemplo não podem ser removidos.")
            raise FileNotFoundError(name)
        path.unlink()
