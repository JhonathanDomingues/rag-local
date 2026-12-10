"""API FastAPI de perguntas e respostas sobre documentos, com citação de fontes."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .chunking import load_corpus
from .llm import get_answerer
from .retriever import BM25Retriever
from .security import scrub

DOCS_DIR = Path(os.getenv("DOCS_DIR", Path(__file__).resolve().parent.parent / "data" / "docs"))


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    top_k: int = Field(default=3, ge=1, le=10)


class Source(BaseModel):
    doc: str
    chunk: int
    score: float
    sanitized: bool


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]
    backend: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.retriever = BM25Retriever(load_corpus(DOCS_DIR))
    app.state.answerer = get_answerer()
    yield


app = FastAPI(title="RAG Jurídico Local", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "chunks": len(app.state.retriever.chunks), "backend": app.state.answerer.name}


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
            sources.append(Source(doc=chunk.doc, chunk=chunk.index, score=round(score, 3), sanitized=flagged))

    if not contexts:
        raise HTTPException(404, "Nenhum trecho seguro encontrado.")

    try:
        answer = app.state.answerer.answer(req.question, contexts)
    except (httpx.HTTPError, RuntimeError, KeyError, IndexError) as exc:
        raise HTTPException(502, f"Falha ao consultar o backend '{app.state.answerer.name}': {exc}") from exc
    return AskResponse(answer=answer, sources=sources, backend=app.state.answerer.name)
