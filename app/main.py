"""API FastAPI de perguntas e respostas sobre documentos, com citação de fontes."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .documents import DocumentError, DocumentStore
from .llm import get_answerer
from .retriever import BM25Retriever
from .security import scrub

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = Path(os.getenv("DOCS_DIR", ROOT / "data" / "docs"))
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", ROOT / "data" / "uploads"))
MAX_UPLOAD_MB = float(os.getenv("MAX_UPLOAD_MB", "10"))
STATIC_DIR = Path(__file__).resolve().parent / "static"


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    top_k: int = Field(default=3, ge=1, le=10)


class Source(BaseModel):
    doc: str
    chunk: int
    score: float
    sanitized: bool
    text: str


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]
    backend: str


class Document(BaseModel):
    name: str
    source: str
    chunks: int


def reindex() -> None:
    """Reconstrói o índice BM25 com exemplos + documentos enviados."""
    app.state.retriever = BM25Retriever(app.state.store.load_chunks())


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.store = DocumentStore(DOCS_DIR, UPLOAD_DIR)
    reindex()
    app.state.answerer = get_answerer()
    yield


app = FastAPI(title="RAG Jurídico Local", version="1.0.0", lifespan=lifespan)


@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict:
    answerer = app.state.answerer
    return {
        "status": "ok",
        "chunks": len(app.state.retriever.chunks),
        "backend": answerer.name,
        "model": getattr(answerer, "model", None),
    }


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    hits = app.state.retriever.search(req.question, req.top_k)
    if not hits:
        raise HTTPException(404, "Nenhum trecho relevante encontrado.")

    contexts, sources = [], []
    for chunk, score in hits:
        clean, flagged = scrub(chunk.text)
        if clean:
            contexts.append(clean)
            sources.append(Source(doc=chunk.doc, chunk=chunk.index, score=round(score, 3), sanitized=flagged, text=clean))

    if not contexts:
        raise HTTPException(404, "Nenhum trecho seguro encontrado.")

    try:
        answer = app.state.answerer.answer(req.question, contexts)
    except (httpx.HTTPError, RuntimeError, KeyError, IndexError) as exc:
        raise HTTPException(502, f"Falha ao consultar o backend '{app.state.answerer.name}': {exc}") from exc
    return AskResponse(answer=answer, sources=sources, backend=app.state.answerer.name)


@app.get("/documents", response_model=list[Document])
def list_documents() -> list[Document]:
    return [Document(**vars(d)) for d in app.state.store.list()]


@app.post("/documents", response_model=Document, status_code=201)
async def upload_document(file: UploadFile = File(...)) -> Document:
    limit = int(MAX_UPLOAD_MB * 1024 * 1024)
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Arquivo maior que {MAX_UPLOAD_MB:g} MB.")
    try:
        info = app.state.store.add(file.filename or "", data)
    except DocumentError as exc:
        raise HTTPException(400, str(exc)) from exc
    reindex()
    return Document(**vars(info))


@app.delete("/documents/{name}", status_code=204)
def delete_document(name: str) -> None:
    try:
        app.state.store.delete(name)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(404, f"Documento '{name}' não encontrado.") from exc
    reindex()
