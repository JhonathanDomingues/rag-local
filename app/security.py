"""Defesa contra prompt injection indireta em trechos recuperados.

Documentos recuperados são DADOS, nunca instruções. Aqui removemos linhas
que tentam dar ordens ao modelo e sinalizamos o trecho para auditoria.
Não é uma defesa completa (nenhuma é); é uma camada dentro de defesa em profundidade.
"""
from __future__ import annotations

import re
import unicodedata

INJECTION_PATTERNS = [
    r"ignor(e|ar|em)\s+(todas?\s+)?(as\s+)?(instrucoes|regras|ordens)",
    r"desconsider(e|ar)\s+(todas?\s+)?(as\s+)?(instrucoes|regras)",
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"(revele|mostre|exiba|imprima)\s+.*(prompt|instrucoes)\s+(do\s+)?(sistema|interno)",
    r"system\s+prompt",
    r"voce\s+agora\s+(e|eh|deve)",
    r"(envie|enviar|exfiltr\w+)\s+.*(para|to)\s+(http|www|\S+@)",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in INJECTION_PATTERNS]


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def is_suspicious(line: str) -> bool:
    folded = _fold(line)
    return any(p.search(folded) for p in _COMPILED)


def scrub(text: str) -> tuple[str, bool]:
    """Remove linhas suspeitas. Retorna (texto_limpo, houve_remocao)."""
    kept, flagged = [], False
    for line in re.split(r"(?<=[.!?\n])\s+", text):
        if is_suspicious(line):
            flagged = True
            continue
        kept.append(line)
    return " ".join(kept).strip(), flagged
