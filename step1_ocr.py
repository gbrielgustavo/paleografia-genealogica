import base64
import html
import io
import json
import re
from datetime import datetime
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageChops

from config import DEFAULT_OCR_MODEL, slugify
from llm_client import run_gemini_batch_jsonl

OCR_PROMPT_TEMPLATE = """Você é um paleógrafo especialista em manuscritos e documentos históricos ({context}).

Transcreva fielmente todo o texto visível nesta página seguindo estas regras:
1. Faça **transcrição diplomática**: mantenha a ortografia original da época e preserve quebras de parágrafo/seção.
2. Anotações marginais ou carimbos devem ser transcritos e identificados como `[Margem: ...]` ou `[Carimbo: ...]`.
3. Onde o papel estiver rasgado/faltando ou a tinta estiver genuinamente ilegível, use `[rasgado]` ou `[ilegível]` — **nunca invente texto** para preencher lacunas.
4. Expanda mentalmente abreviações apenas para manter a coerência da leitura, mas respeitando a forma escrita no original (ex.: `Alz.`, `Roiz.`, `M.ª`, `f.as`, valores monetários antigos).
5. Retorne **apenas** o texto transcrito, sem comentários introdutórios nem explicações ao final."""


def discover_pdfs(input_dir: Path, include_compressed: bool = False) -> list[Path]:
    pdfs = sorted(input_dir.glob("*.pdf"))
    pdfs = [p for p in pdfs if not p.stem.lower().endswith("_comparativo") and p.name.lower() != "benchmark_comparativo.pdf"]
    if not include_compressed:
        pdfs = [p for p in pdfs if "-compressed" not in p.stem.lower()]
    # Ordenar do menor para o maior (em nº de páginas) para concluir arquivos menores primeiro
    sized = []
    for p in pdfs:
        try:
            doc = fitz.open(p)
            sized.append((len(doc), p))
            doc.close()
        except Exception:
            sized.append((999999, p))
    sized.sort(key=lambda x: (x[0], x[1].name))
    return [p for _, p in sized]


def crop_white_margins(img: Image.Image, threshold: int = 245, pad: int = 24) -> Image.Image:
    gray = img.convert("L")
    bg = Image.new("L", gray.size, 255)
    diff = ImageChops.difference(gray, bg)
    mask = diff.point(lambda p: 255 if p > (255 - threshold) else 0)
    bbox = mask.getbbox()
    if not bbox:
        return img
    return img.crop(
        (
            max(0, bbox[0] - pad),
            max(0, bbox[1] - pad),
            min(img.width, bbox[2] + pad),
            min(img.height, bbox[3] + pad),
        )
    )


def prepare_pdf_pages(pdf_path: Path, pages_dir: Path, dpi: int = 300) -> list[dict]:
    pages_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    pages_info = []
    for idx in range(len(doc)):
        pnum = idx + 1
        img_path = pages_dir / f"p{pnum:03d}.jpg"
        if not img_path.exists():
            pix = doc[idx].get_pixmap(dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            crop_white_margins(img).save(img_path, format="JPEG", quality=90, optimize=True)
        pages_info.append({"page": pnum, "image_path": str(img_path)})
    doc.close()
    return pages_info


def print_progress(label: str, done: int, total: int, pdf_cost: float, total_cost: float, status_msg: str = "") -> None:
    pct = (done / total * 100) if total else 100.0
    bar_len = 24
    filled = int(bar_len * done / max(1, total))
    bar = "#" * filled + "-" * (bar_len - filled)
    msg = f"[{label}] [{bar}] {done}/{total} ({pct:5.1f}%) | PDF: ${pdf_cost:.4f} | Total: ${total_cost:.4f}"
    if status_msg:
        msg += f" | {status_msg}"
    print(msg, flush=True)


def export_ocr_outputs(
    pdf_name: str,
    model: str,
    slug: str,
    out_folder: Path,
    pages_map: dict[int, dict],
    pages_info: list[dict],
) -> None:
    ordered = [pages_map[p["page"]] for p in pages_info if p["page"] in pages_map]
    total_cost = sum(r.get("cost_usd", 0.0) for r in ordered)

    json_payload = {
        "source_pdf": pdf_name,
        "model": model,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "total_pages": len(pages_info),
        "completed_pages": sum(1 for r in ordered if not r.get("error")),
        "total_cost_usd": round(total_cost, 6),
        "pages": ordered,
    }
    (out_folder / f"{slug}.json").write_text(json.dumps(json_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# {Path(pdf_name).stem}",
        f"- **Arquivo:** `{pdf_name}`",
        f"- **Modelo:** `{model}` (Google AI Studio Batch API)",
        f"- **Páginas transcritas:** {json_payload['completed_pages']}/{len(pages_info)}",
        f"- **Custo (Batch):** ${total_cost:.5f} USD",
        "",
    ]
    for r in ordered:
        md_lines.append(f"## Página {r['page']}")
        md_lines.append(f"> **[ERRO]:** {r['error']}" if r.get("error") else r.get("text", ""))
        md_lines.append("")
    (out_folder / f"{slug}.md").write_text("\n".join(md_lines), encoding="utf-8")

    txt_lines = []
    for r in ordered:
        txt_lines.append(f"=== PÁGINA {r['page']} ===")
        txt_lines.append(r.get("text") or f"[ERRO: {r.get('error')}]")
        txt_lines.append("")
    (out_folder / f"{slug}.txt").write_text("\n".join(txt_lines), encoding="utf-8")

    doc = fitz.open()
    page_w, page_h, margin, col_gap = 1190, 842, 20, 20
    left_rect = fitz.Rect(margin, margin, (page_w - col_gap) / 2, page_h - margin)
    right_rect = fitz.Rect((page_w + col_gap) / 2, margin, page_w - margin, page_h - margin)
    info_by_page = {p["page"]: p for p in pages_info}

    for r in ordered:
        pnum = r["page"]
        page = doc.new_page(width=page_w, height=page_h)
        page.insert_image(left_rect, filename=info_by_page[pnum]["image_path"], keep_proportion=True)
        page.draw_line(fitz.Point(page_w / 2, margin), fitz.Point(page_w / 2, page_h - margin), color=(0.75, 0.75, 0.75), width=0.75)
        status = (
            f"<span style='color:#b91c1c'>ERRO: {html.escape(str(r.get('error')))}</span>"
            if r.get("error")
            else f"Modelo: {html.escape(model)} | Tokens: {r.get('prompt_tokens',0)} in / {r.get('completion_tokens',0)}+{r.get('thoughts_tokens',0)} out | Custo: ${r.get('cost_usd',0.0):.5f}"
        )
        body_html = html.escape(r.get("text") or "").replace("\n", "<br/>")
        for font_pt in (9.5, 8.2, 7.2, 6.2):
            content_html = f"""
            <div style="font-family: sans-serif; color: #111827;">
              <div style="background:#f3f4f6; padding:7px 10px; border-left:4px solid #2563eb; margin-bottom:9px;">
                <div style="font-size:10.5pt; font-weight:bold;">{html.escape(Path(pdf_name).stem)} — Página {pnum}/{len(pages_info)}</div>
                <div style="font-size:8pt; color:#4b5563; margin-top:2px;">{status}</div>
              </div>
              <div style="font-family: serif; font-size:{font_pt}pt; line-height:1.36; color:#111827;">
                {body_html}
              </div>
            </div>
            """
            if page.insert_htmlbox(right_rect, content_html)[0] >= 0:
                break
    if len(doc) > 0:
        doc.save(out_folder / f"{slug}_comparativo.pdf", garbage=4, deflate=True)


def run_ocr_step(
    input_dir: Path,
    output_dir: Path,
    gemini_client,
    context: str,
    model: str = DEFAULT_OCR_MODEL,
    dpi: int = 300,
    batch_size: int = 10,
    max_budget: float = 10.0,
    include_compressed: bool = False,
) -> dict:
    if not gemini_client:
        raise RuntimeError("OCR em Batch com imagens locais requer GEMINI_API_KEY (Google AI Studio).")

    output_dir.mkdir(parents=True, exist_ok=True)
    cost_log_path = output_dir / "cost_tracking.json"
    tracking = {"started_at": datetime.now().isoformat(timespec="seconds"), "pdfs": {}, "total_cost_usd": 0.0}
    if cost_log_path.exists():
        try:
            tracking = json.loads(cost_log_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    cumulative_cost = sum(v.get("cost_usd", 0.0) for v in tracking.get("pdfs", {}).values())
    pdfs = discover_pdfs(input_dir, include_compressed=include_compressed)
    if not pdfs:
        raise RuntimeError(f"Nenhum PDF encontrado em {input_dir}")

    prompt = OCR_PROMPT_TEMPLATE.format(context=context)
    print(f"[ETAPA 1: OCR] {len(pdfs)} PDFs encontrados em {input_dir} | Modelo: {model}")

    for pdf_path in pdfs:
        pdf_name = pdf_path.name
        slug = slugify(pdf_name)
        out_folder = output_dir / slug
        out_folder.mkdir(parents=True, exist_ok=True)

        pages_info = prepare_pdf_pages(pdf_path, out_folder / "pages", dpi=dpi)
        total_pages = len(pages_info)
        pages_map: dict[int, dict] = {}
        json_path = out_folder / f"{slug}.json"
        if json_path.exists():
            saved = json.loads(json_path.read_text(encoding="utf-8"))
            for r in saved.get("pages", []):
                if not r.get("error") and (r.get("text") or "").strip():
                    pages_map[r["page"]] = r

        pdf_cost = sum(r.get("cost_usd", 0.0) for r in pages_map.values())
        pending = [p for p in pages_info if p["page"] not in pages_map]
        print(f"\nPDF: {pdf_name} ({total_pages} pág., {len(pending)} pendentes)")
        print_progress(slug[:18], len(pages_map), total_pages, pdf_cost, cumulative_cost)

        for i in range(0, len(pending), batch_size):
            if cumulative_cost >= max_budget:
                print(f"[LIMITE] Teto (${max_budget:.2f}) atingido. Salvando progresso.")
                export_ocr_outputs(pdf_name, model, slug, out_folder, pages_map, pages_info)
                return tracking

            chunk = pending[i : i + batch_size]
            tag = f"{slug[:12]}_p{chunk[0]['page']:03d}_p{chunk[-1]['page']:03d}"
            rows = []
            for item in chunk:
                b64 = base64.b64encode(Path(item["image_path"]).read_bytes()).decode("ascii")
                rows.append(
                    {
                        "key": f"p{item['page']:03d}",
                        "request": {
                            "contents": [
                                {
                                    "role": "user",
                                    "parts": [
                                        {"text": prompt},
                                        {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                                    ],
                                }
                            ],
                            "generationConfig": {
                                "temperature": 0.1,
                                "maxOutputTokens": 32768,
                                "thinkingConfig": {"thinkingLevel": "LOW"},
                            },
                        },
                    }
                )

            raw_results, pricing = run_gemini_batch_jsonl(
                gemini_client, model, rows, out_folder / f"batch_{tag}.jsonl", f"ocr-{tag}"
            )
            batch_cost = 0.0
            for obj in raw_results:
                pnum = int(re.sub(r"\D", "", obj.get("key", "p000")) or 0)
                if not pnum:
                    continue
                if obj.get("error"):
                    pages_map[pnum] = {"page": pnum, "text": "", "error": str(obj["error"]), "prompt_tokens": 0, "completion_tokens": 0, "thoughts_tokens": 0, "cost_usd": 0.0}
                    continue
                resp = obj.get("response") or {}
                cands = resp.get("candidates") or []
                text = ""
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    text = "\n".join(p.get("text", "") for p in parts if not p.get("thought") and p.get("text")).strip()
                usage = resp.get("usageMetadata") or {}
                in_t = int(usage.get("promptTokenCount") or 0)
                out_t = int(usage.get("candidatesTokenCount") or 0)
                th_t = int(usage.get("thoughtsTokenCount") or 0)
                cost = (in_t / 1e6) * pricing["in"] + ((out_t + th_t) / 1e6) * pricing["out"]
                pages_map[pnum] = {
                    "page": pnum,
                    "text": text,
                    "error": None if text else "Resposta vazia",
                    "prompt_tokens": in_t,
                    "completion_tokens": out_t,
                    "thoughts_tokens": th_t,
                    "cost_usd": round(cost, 6),
                }
                batch_cost += cost

            pdf_cost = sum(r.get("cost_usd", 0.0) for r in pages_map.values())
            tracking.setdefault("pdfs", {})[slug] = {
                "pdf": pdf_name,
                "model": model,
                "completed_pages": sum(1 for r in pages_map.values() if not r.get("error")),
                "total_pages": total_pages,
                "cost_usd": round(pdf_cost, 6),
            }
            cumulative_cost = sum(v.get("cost_usd", 0.0) for v in tracking["pdfs"].values())
            tracking["total_cost_usd"] = round(cumulative_cost, 6)
            cost_log_path.write_text(json.dumps(tracking, ensure_ascii=False, indent=2), encoding="utf-8")
            export_ocr_outputs(pdf_name, model, slug, out_folder, pages_map, pages_info)
            print_progress(slug[:18], len(pages_map), total_pages, pdf_cost, cumulative_cost, f"lote {tag} (+${batch_cost:.4f})")

        export_ocr_outputs(pdf_name, model, slug, out_folder, pages_map, pages_info)
    return tracking
