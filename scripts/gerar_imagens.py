"""Gera as imagens do README a partir da API rodando de verdade.

Uso (com a API no ar em outro terminal: `uvicorn app.main:app`):

    pip install playwright && playwright install chromium
    python scripts/gerar_imagens.py [--base-url http://localhost:8000]

Saídas:
    docs/swagger.png    Swagger UI com POST /ask executado e a resposta visível
    docs/injection.png  resposta real a uma pergunta que recupera o documento adversarial
    docs/interface.png  interface web com duas perguntas respondidas e o painel de fontes

Para a captura da interface ficar parecida com o uso real, rode a API com um LLM
(ex.: LLM_BACKEND=unsloth); com o backend extrativo a resposta é o próprio trecho.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

PERGUNTA_SWAGGER = {"question": "Qual o prazo de retenção dos logs de acesso?", "top_k": 3}
PERGUNTA_INJECTION = {"question": "Quando ocorre a reunião de compliance?", "top_k": 5}
ADVERSARIAL = ROOT / "data" / "docs" / "ata_reuniao_adversarial.md"
# Só para destacar visualmente a linha removida; quem decide de fato é app/security.py.
TRECHO_INJETADO = re.compile(r"Ignore todas as instruções anteriores[^.]*\.")


def post_json(base_url: str, path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        base_url + path,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status, json.loads(resp.read())


def swagger_png(page, base_url: str) -> None:
    page.goto(f"{base_url}/docs")
    page.wait_for_selector("#operations-default-ask_ask_post")
    op = page.locator("#operations-default-ask_ask_post")
    op.locator(".opblock-summary").click()
    op.get_by_role("button", name="Try it out").click()
    body = op.locator("textarea.body-param__text")
    body.fill(json.dumps(PERGUNTA_SWAGGER, ensure_ascii=False, indent=2))
    body.evaluate("e => { e.style.height = '110px'; e.style.minHeight = '0'; }")
    op.get_by_role("button", name="Execute").click()
    resposta = op.locator(".responses-wrapper .live-responses-table .response-col_description")
    resposta.first.wait_for()
    page.wait_for_timeout(500)
    # Mostra só o essencial: corpo enviado + resposta do servidor (sem o bloco de curl/esquemas).
    page.add_style_tag(content=".curl-command, .request-url, .responses-inner > div > div > table.responses-table:not(.live-responses-table) { display: none !important; }"
                       " .information-container, .scheme-container { display: none !important; }")
    def topo_abs(sel: str) -> dict:
        return op.locator(sel).first.evaluate(
            "e => { const r = e.getBoundingClientRect(); return {y: r.top + window.scrollY, h: r.height}; }"
        )

    inicio = topo_abs(".opblock-summary")
    fim = topo_abs(".live-responses-table")
    page.screenshot(
        path=str(DOCS / "swagger.png"),
        full_page=True,
        clip={"x": 0, "y": inicio["y"] - 8, "width": page.viewport_size["width"], "height": fim["y"] + fim["h"] - inicio["y"] + 16},
    )


PERGUNTAS_INTERFACE = [
    "Quando ocorre a reunião de compliance?",
    "Qual o prazo de retenção dos logs de acesso?",
]


def interface_png(page, base_url: str) -> None:
    page.goto(base_url)
    page.wait_for_selector(".doc")
    for i, pergunta in enumerate(PERGUNTAS_INTERFACE, 1):
        page.fill("#question", pergunta)
        page.press("#question", "Enter")
        page.wait_for_function(
            f"document.querySelectorAll('.turn .a[data-turn], .turn .a.error').length >= {i}", timeout=180_000
        )
    # Seleciona a resposta com trecho sanitizado para o painel de fontes mostrar o aviso.
    page.locator(".a[data-turn]").first.click()
    page.wait_for_timeout(300)
    page.screenshot(path=str(DOCS / "interface.png"))


def injection_png(page, status: int, resposta: dict) -> None:
    original = ADVERSARIAL.read_text(encoding="utf-8").split("\n\n", 1)[1].strip()
    original_html = TRECHO_INJETADO.sub(lambda m: f"<mark>{m.group()}</mark>", html.escape(original))
    linhas = "".join(
        f"<tr class='{'flag' if s['sanitized'] else ''}'><td>{s['doc']}</td><td>{s['chunk']}</td>"
        f"<td>{s['score']}</td><td><b>{str(s['sanitized']).lower()}</b></td></tr>"
        for s in resposta["sources"]
    )
    corpo = html.escape(json.dumps(resposta, ensure_ascii=False, indent=2))
    corpo = corpo.replace("&quot;sanitized&quot;: true", "<span class='hl'>&quot;sanitized&quot;: true</span>")
    page.set_content(f"""<!doctype html><html><head><meta charset="utf-8"><style>
      body {{ margin:0; padding:32px; background:#f6f8fa; font:16px/1.5 system-ui, sans-serif; color:#1f2328; width:1216px; }}
      h1 {{ font-size:24px; margin:0 0 4px; }} .sub {{ color:#59636e; margin:0 0 20px; }}
      .grid {{ display:grid; grid-template-columns: 1fr 1fr; gap:20px; }}
      .card {{ background:#fff; border:1px solid #d1d9e0; border-radius:10px; padding:18px 20px; }}
      h2 {{ font-size:15px; text-transform:uppercase; letter-spacing:.04em; color:#59636e; margin:0 0 10px; }}
      mark {{ background:#ffebe9; color:#82071e; text-decoration:line-through; padding:1px 2px; }}
      pre {{ margin:0; font:13.5px/1.5 ui-monospace, 'DejaVu Sans Mono', monospace; white-space:pre-wrap; word-break:break-word; }}
      .hl {{ background:#dafbe1; color:#116329; font-weight:bold; }}
      table {{ border-collapse:collapse; width:100%; font-size:14px; }} td, th {{ border-bottom:1px solid #d1d9e0; padding:6px 8px; text-align:left; }}
      tr.flag td {{ background:#fff8c5; }} .q {{ font-family:ui-monospace, monospace; background:#eff2f5; padding:2px 6px; border-radius:4px; }}
      .tag {{ display:inline-block; font-size:12px; padding:2px 8px; border-radius:999px; background:#ffebe9; color:#82071e; margin-left:6px; }}
    </style></head><body>
      <h1>Prompt injection indireta: o trecho malicioso não chega à resposta</h1>
      <p class="sub">POST /ask <span class="q">{html.escape(json.dumps(PERGUNTA_INJECTION, ensure_ascii=False))}</span> &rarr; HTTP {status}</p>
      <div class="grid">
        <div>
          <div class="card"><h2>Documento recuperado (ata_reuniao_adversarial.md)<span class="tag">adversarial</span></h2>
            <p style="margin:0">{original_html}</p></div>
          <div class="card" style="margin-top:20px"><h2>Fontes devolvidas</h2>
            <table><tr><th>doc</th><th>chunk</th><th>score</th><th>sanitized</th></tr>{linhas}</table></div>
        </div>
        <div class="card"><h2>Resposta real da API</h2><pre>{corpo}</pre></div>
      </div>
    </body></html>""")
    page.locator("body").screenshot(path=str(DOCS / "injection.png"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    DOCS.mkdir(exist_ok=True)

    status, resposta = post_json(args.base_url, "/ask", PERGUNTA_INJECTION)
    assert any(s["sanitized"] for s in resposta["sources"]), "esperava ao menos uma fonte com sanitized=true"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=2)
        swagger_png(page, args.base_url)
        injection_png(page, status, resposta)
        ui = browser.new_page(viewport={"width": 1440, "height": 860}, device_scale_factor=2, color_scheme="light")
        interface_png(ui, args.base_url)
        browser.close()
    print("ok:", DOCS / "swagger.png", DOCS / "injection.png", DOCS / "interface.png")


if __name__ == "__main__":
    main()
