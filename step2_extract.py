import json
from datetime import datetime
from pathlib import Path

from config import DEFAULT_EXTRACT_MODEL
from llm_client import run_gemini_batch_jsonl

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "local_id": {"type": "string"},
                    "name_literal": {"type": "string"},
                    "name_normalized": {"type": "string"},
                    "aliases_in_window": {"type": "array", "items": {"type": "string"}},
                    "role_group": {
                        "type": "string",
                        "enum": ["familia_herdeiros", "juizo_terceiros", "escravizados", "outro"],
                    },
                    "roles": {"type": "array", "items": {"type": "string"}},
                    "sex": {"type": "string", "enum": ["M", "F", "desconhecido"]},
                    "marital_status": {
                        "type": "string",
                        "enum": ["solteiro", "casado", "viuvo", "separado_desquitado", "desconhecido"],
                    },
                    "age_text": {"type": "string"},
                    "birth_status": {
                        "type": "string",
                        "enum": ["legitimo", "natural_ilegitimo", "adulterino", "exposto_criado", "adotivo", "nao_informado"],
                    },
                    "is_deceased": {"type": "boolean"},
                    "is_absent": {"type": "boolean"},
                    "has_ocr_uncertainty": {"type": "boolean"},
                    "evidence": {
                        "type": "object",
                        "properties": {
                            "page": {"type": "integer"},
                            "quote": {"type": "string"},
                        },
                        "required": ["page", "quote"],
                    },
                },
                "required": [
                    "local_id", "name_literal", "name_normalized", "aliases_in_window",
                    "role_group", "roles", "sex", "marital_status", "age_text",
                    "birth_status", "is_deceased", "is_absent", "has_ocr_uncertainty", "evidence",
                ],
            },
        },
        "unions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "local_id": {"type": "string"},
                    "partner1_id": {"type": "string"},
                    "partner2_id": {"type": "string"},
                    "union_type": {
                        "type": "string",
                        "enum": ["casamento_religioso_civil", "uniao_extraconjugal", "noivado", "outro"],
                    },
                    "marriage_order_note": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["vigente", "dissolvida_por_viuvez", "separacao_divorcio", "desconhecido"],
                    },
                    "confidence_local": {"type": "integer"},
                    "confidence_reason": {"type": "string"},
                    "evidence": {
                        "type": "object",
                        "properties": {"page": {"type": "integer"}, "quote": {"type": "string"}},
                        "required": ["page", "quote"],
                    },
                },
                "required": [
                    "local_id", "partner1_id", "partner2_id", "union_type",
                    "marriage_order_note", "status", "confidence_local", "confidence_reason", "evidence",
                ],
            },
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject_id": {"type": "string"},
                    "relation_type": {
                        "type": "string",
                        "enum": [
                            "filho_de", "pai_mae_de", "conjuge_de", "ex_conjuge_de",
                            "amante_parceiro_extraconjugal", "irmao_de", "meio_irmao_de",
                            "avo_de", "neto_de", "sogro_de", "genro_nora_de",
                            "tio_sobrinho_de", "primo_de", "padrinho_madrinha_de",
                            "tutor_curador_de", "senhor_de_escravizado", "outro",
                        ],
                    },
                    "relation_detail": {"type": "string"},
                    "object_id": {"type": "string"},
                    "union_id": {"type": "string"},
                    "confidence_local": {"type": "integer"},
                    "confidence_reason": {"type": "string"},
                    "has_ocr_uncertainty": {"type": "boolean"},
                    "evidence": {
                        "type": "object",
                        "properties": {"page": {"type": "integer"}, "quote": {"type": "string"}},
                        "required": ["page", "quote"],
                    },
                },
                "required": [
                    "subject_id", "relation_type", "relation_detail", "object_id",
                    "union_id", "confidence_local", "confidence_reason", "has_ocr_uncertainty", "evidence",
                ],
            },
        },
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "person_ids": {"type": "array", "items": {"type": "string"}},
                    "union_id": {"type": "string"},
                    "event_type": {
                        "type": "string",
                        "enum": [
                            "nascimento", "batismo", "crisma", "casamento", "separacao_divorcio",
                            "obito", "sepultamento", "testamento", "abertura_inventario",
                            "partilha_avaliacao", "moradia_residencia", "mudanca_ausencia",
                            "emancipacao_tutela", "outro",
                        ],
                    },
                    "event_type_other": {"type": "string"},
                    "date_literal": {"type": "string"},
                    "date_iso_or_approx": {"type": "string"},
                    "location": {
                        "type": "object",
                        "properties": {
                            "local_literal": {"type": "string"},
                            "fazenda_sitio": {"type": "string"},
                            "arraial_freguesia": {"type": "string"},
                            "vila_cidade": {"type": "string"},
                            "comarca": {"type": "string"},
                            "uf": {"type": "string"},
                        },
                        "required": ["local_literal", "fazenda_sitio", "arraial_freguesia", "vila_cidade", "comarca", "uf"],
                    },
                    "notes": {"type": "string"},
                    "confidence_local": {"type": "integer"},
                    "evidence": {
                        "type": "object",
                        "properties": {"page": {"type": "integer"}, "quote": {"type": "string"}},
                        "required": ["page", "quote"],
                    },
                },
                "required": [
                    "person_ids", "union_id", "event_type", "event_type_other",
                    "date_literal", "date_iso_or_approx", "location", "notes", "confidence_local", "evidence",
                ],
            },
        },
    },
    "required": ["people", "unions", "relations", "events"],
}

EXTRACT_SYSTEM_PROMPT = """Você é um historiador e genealogista especialista em documentos históricos ({context}).

Sua tarefa é extrair TODAS as pessoas, uniões, relações de parentesco/sociais e eventos (com datas e locais) presentes no trecho transcrito abaixo, seguindo regras rígidas de fidelidade documental:

1. **Pessoas (`people`):**
   - Crie um `local_id` sequencial (`P1`, `P2`, ...) para cada pessoa distinta dentro desta janela de páginas.
   - `name_literal`: grafia exata do OCR, preservando `[rasgado]` ou `[ilegível]` se o nome estiver truncado.
   - `name_normalized`: normalize apenas abreviações evidentes e grafia arcaica (ex.: "Anna" -> "Ana", "Jezus" -> "Jesus", "Alz." -> "Alves", "Roiz." -> "Rodrigues", "M.ª" -> "Maria"). Se houver `[rasgado]`/`[ilegível]`, mantenha o marcador e marque `has_ocr_uncertainty = true`.
   - `aliases_in_window`: outros nomes, sobrenomes, apelidos ou nomes de batismo/registro usados para a mesma pessoa nesta janela.
   - Separe corretamente `role_group`: `familia_herdeiros`, `juizo_terceiros` (juiz, escrivão, avaliadores, testemunhas, credores sem parentesco), `escravizados`, ou `outro`.
   - Atenção a **homônimos**: se houver pai e filho ou dois parentes com o mesmo nome, crie `P` distintos!

2. **Uniões (`unions`):**
   - Registre casamentos (1ªs, 2ªs, 3ªs núpcias, viuvez), uniões extraconjugais, separações/divórcios/desquites. Use `marriage_order_note` para indicar a ordem.

3. **Relações (`relations`):**
   - Extraia apenas relações com base textual nesta janela. Preencha `union_id` sempre que o texto indicar de qual casamento/união o filho é fruto.
   - Se for um vínculo fora da lista padrão, use `relation_type = "outro"` e descreva em `relation_detail`.

4. **Eventos (`events`):**
   - Extraia eventos com datas e/ou locais relevantes (inclusive usando `event_type = "outro"` com `event_type_other` para alforrias, ordenações, compras/vendas, etc.).
   - Sempre que possível, preencha os campos estruturados de `location`.

5. **Confiabilidade (`confidence_local` de 0 a 100) e Evidência:**
   - **95–100**: declaração explícita e íntegra no texto. **70–90**: relação explícita com pequena variação ou inferência de 1 passo. **40–69**: trecho parcialmente `[rasgado]`/`[ilegível]` ou possível homônimo. **10–39**: indício fraco.
   - Toda entrada DEVE citar `evidence.page` e `evidence.quote` literal curto."""


def discover_transcribed_docs(output_dir: Path) -> list[dict]:
    items = []
    for sub in sorted(output_dir.iterdir()):
        if not sub.is_dir() or sub.name.startswith("pass_") or sub.name.startswith("genealogia"):
            continue
        jp = sub / f"{sub.name}.json"
        if jp.exists():
            items.append({"slug": sub.name, "json_path": jp})
    return items


def build_windows(pages: list[dict], window_size: int = 8, overlap: int = 2) -> list[dict]:
    step = max(1, window_size - overlap)
    ordered = sorted(pages, key=lambda p: p["page"])
    windows = []
    idx, w_num = 0, 1
    while idx < len(ordered):
        chunk = ordered[idx : idx + window_size]
        p_start, p_end = chunk[0]["page"], chunk[-1]["page"]
        blocks = [f"=== PÁGINA {p['page']} ===\n{(p.get('text') or '[VAZIO]').strip()}" for p in chunk]
        windows.append(
            {
                "window_id": f"w{w_num:03d}_p{p_start:03d}_p{p_end:03d}",
                "page_start": p_start,
                "page_end": p_end,
                "prompt_text": "\n\n".join(blocks),
            }
        )
        if idx + window_size >= len(ordered):
            break
        idx += step
        w_num += 1
    return windows


def run_extraction_step(
    output_dir: Path,
    gemini_client,
    context: str,
    model: str = DEFAULT_EXTRACT_MODEL,
    window_size: int = 8,
    overlap: int = 2,
    max_budget: float = 5.0,
) -> dict:
    if not gemini_client:
        raise RuntimeError("Extração em Batch requer GEMINI_API_KEY (Google AI Studio).")

    docs = discover_transcribed_docs(output_dir)
    if not docs:
        raise RuntimeError(f"Nenhuma transcrição encontrada em {output_dir}")

    cost_log_path = output_dir / "genealogia_cost_tracking.json"
    tracking = {"started_at": datetime.now().isoformat(timespec="seconds"), "pdfs": {}, "total_cost_usd": 0.0}
    if cost_log_path.exists():
        try:
            tracking = json.loads(cost_log_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    cumulative_cost = sum(v.get("cost_usd", 0.0) for v in tracking.get("pdfs", {}).values())
    sys_prompt = EXTRACT_SYSTEM_PROMPT.format(context=context)

    print(f"\n[ETAPA 2: EXTRAÇÃO GENEALÓGICA] {len(docs)} documentos | Modelo: {model}")
    for item in docs:
        slug = item["slug"]
        out_folder = output_dir / slug
        ocr_data = json.loads(item["json_path"].read_text(encoding="utf-8"))
        pdf_name = ocr_data.get("source_pdf", slug)
        windows = build_windows(ocr_data.get("pages", []), window_size, overlap)

        raw_out_path = out_folder / f"{slug}_genealogia_raw.json"
        existing_by_wid = {}
        if raw_out_path.exists():
            saved = json.loads(raw_out_path.read_text(encoding="utf-8"))
            for w in saved.get("windows", []):
                if not w.get("error") and w.get("data"):
                    existing_by_wid[w["window_id"]] = w

        pending = [w for w in windows if w["window_id"] not in existing_by_wid]
        print(f"  Documento: {pdf_name} | Janelas: {len(windows)} | Pendentes: {len(pending)}")
        if cumulative_cost >= max_budget:
            print(f"[LIMITE] Teto (${max_budget:.2f}) atingido. Parando.")
            return tracking

        if pending:
            rows = []
            for w in pending:
                user_prompt = f"DOCUMENTO: {pdf_name}\nJANELA: Páginas {w['page_start']} a {w['page_end']}\n\n{w['prompt_text']}"
                rows.append(
                    {
                        "key": w["window_id"],
                        "request": {
                            "systemInstruction": {"parts": [{"text": sys_prompt}]},
                            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                            "generationConfig": {
                                "temperature": 0.1,
                                "maxOutputTokens": 32768,
                                "responseMimeType": "application/json",
                                "responseJsonSchema": EXTRACTION_SCHEMA,
                                "thinkingConfig": {"thinkingLevel": "LOW"},
                            },
                        },
                    }
                )
            raw_results, pricing = run_gemini_batch_jsonl(
                gemini_client, model, rows, out_folder / f"{slug}_genealogia_batch.jsonl", f"ext-{slug[:18]}"
            )
            win_by_id = {w["window_id"]: w for w in pending}
            for obj in raw_results:
                wid = obj.get("key", "")
                meta = win_by_id.get(wid, {"page_start": 0, "page_end": 0})
                if obj.get("error"):
                    existing_by_wid[wid] = {"window_id": wid, "page_start": meta["page_start"], "page_end": meta["page_end"], "error": str(obj["error"]), "data": None, "cost_usd": 0.0}
                    continue
                resp = obj.get("response") or {}
                cands = resp.get("candidates") or []
                raw_text = ""
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    raw_text = "".join(p.get("text", "") for p in parts if not p.get("thought") and p.get("text")).strip()
                parsed_json, err = None, None
                try:
                    parsed_json = json.loads(raw_text)
                except Exception as exc:
                    err = f"JSON parse error: {exc}"
                usage = resp.get("usageMetadata") or {}
                in_t = int(usage.get("promptTokenCount") or 0)
                out_t = int(usage.get("candidatesTokenCount") or 0)
                th_t = int(usage.get("thoughtsTokenCount") or 0)
                cost = (in_t / 1e6) * pricing["in"] + ((out_t + th_t) / 1e6) * pricing["out"]
                existing_by_wid[wid] = {
                    "window_id": wid,
                    "page_start": meta["page_start"],
                    "page_end": meta["page_end"],
                    "error": err,
                    "data": parsed_json,
                    "prompt_tokens": in_t,
                    "completion_tokens": out_t,
                    "thoughts_tokens": th_t,
                    "cost_usd": round(cost, 6),
                }

        ordered_windows = [existing_by_wid[w["window_id"]] for w in windows if w["window_id"] in existing_by_wid]
        pdf_cost = sum(w.get("cost_usd", 0.0) for w in ordered_windows)
        ok_count = sum(1 for w in ordered_windows if not w.get("error") and w.get("data"))
        payload = {
            "source_pdf": pdf_name,
            "slug": slug,
            "model": model,
            "window_size": window_size,
            "overlap": overlap,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "completed_windows": ok_count,
            "total_windows": len(windows),
            "cost_usd": round(pdf_cost, 6),
            "windows": ordered_windows,
        }
        raw_out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        tracking.setdefault("pdfs", {})[slug] = {
            "pdf": pdf_name,
            "completed_windows": ok_count,
            "total_windows": len(windows),
            "cost_usd": round(pdf_cost, 6),
        }
        cumulative_cost = sum(v.get("cost_usd", 0.0) for v in tracking["pdfs"].values())
        tracking["total_cost_usd"] = round(cumulative_cost, 6)
        cost_log_path.write_text(json.dumps(tracking, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"    -> {ok_count}/{len(windows)} janelas | PDF=${pdf_cost:.4f} | Total=${cumulative_cost:.4f}", flush=True)

    return tracking
