import json
import time
from pathlib import Path

import requests
from google import genai
from google.genai import types

from config import BATCH_PRICING, SYNC_PRICING, load_env_key


def get_clients(provider: str, env_dirs: list[Path] | None = None) -> tuple[genai.Client | None, str | None]:
    gemini_client = None
    openrouter_key = None
    if provider == "gemini":
        gemini_client = genai.Client(api_key=load_env_key("GEMINI_API_KEY", env_dirs))
    try:
        openrouter_key = load_env_key("OPENROUTERKEY", env_dirs)
    except Exception:
        openrouter_key = None
    if provider == "openrouter" and not openrouter_key:
        openrouter_key = load_env_key("OPENROUTER_API_KEY", env_dirs)
    return gemini_client, openrouter_key


def run_gemini_batch_jsonl(
    client: genai.Client,
    model: str,
    rows: list[dict],
    jsonl_path: Path,
    display_prefix: str,
    poll_interval: int = 15,
) -> tuple[list[dict], dict]:
    """Envia um arquivo JSONL privado para a Batch API do Google AI Studio e aguarda conclusão."""
    with jsonl_path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    uploaded = client.files.upload(
        file=str(jsonl_path),
        config={"display_name": display_prefix[:36], "mime_type": "jsonl"},
    )
    job = client.batches.create(
        model=model,
        src=uploaded.name,
        config={"display_name": display_prefix[:36]},
    )

    terminal = {
        "JOB_STATE_SUCCEEDED",
        "JOB_STATE_FAILED",
        "JOB_STATE_CANCELLED",
        "JOB_STATE_EXPIRED",
    }
    while True:
        job = client.batches.get(name=job.name)
        state = str(job.state).split(".")[-1]
        if state in terminal:
            break
        time.sleep(poll_interval)

    if state != "JOB_STATE_SUCCEEDED":
        raise RuntimeError(f"Batch {job.name} terminou com estado {state}: {getattr(job, 'error', None)}")

    raw_bytes = client.files.download(file=job.dest.file_name)
    try:
        jsonl_path.unlink(missing_ok=True)
    except Exception:
        pass

    pricing = BATCH_PRICING.get(model, {"in": 2.00, "out": 10.00})
    parsed_rows = [json.loads(line) for line in raw_bytes.decode("utf-8").splitlines() if line.strip()]
    return parsed_rows, pricing


def call_structured_llm(
    provider: str,
    model: str,
    prompt: str,
    schema: dict,
    schema_name: str,
    thinking_level: str,
    gemini_client: genai.Client | None,
    openrouter_key: str | None,
) -> tuple[dict, float]:
    """Executa chamada estruturada em JSON Schema com fallback automático Gemini -> OpenRouter."""
    if provider == "openrouter":
        clean_m = model[7:] if model.startswith("models/") else model
        or_model = clean_m if "/" in clean_m else f"google/{clean_m}"
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {openrouter_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://local-genealogy-pipeline.test",
            "X-Title": "Generic Paleography & Genealogy Pipeline",
        }
        payload = {
            "model": or_model,
            "temperature": 0.1,
            "max_tokens": 32768,
            "reasoning": {"effort": thinking_level.lower()},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            },
            "messages": [{"role": "user", "content": prompt}],
        }
        for attempt in range(3):
            r = requests.post(url, headers=headers, json=payload, timeout=240)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code != 200:
                raise RuntimeError(f"OpenRouter HTTP {r.status_code}: {r.text[:500]}")
            data = r.json()
            raw = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            cost = float(usage.get("cost") or 0.0)
            return json.loads(raw), cost
        raise RuntimeError("OpenRouter falhou após 3 tentativas.")

    try:
        resp = gemini_client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.1,
                max_output_tokens=32768,
                response_mime_type="application/json",
                response_json_schema=schema,
                thinking_config=types.ThinkingConfig(thinking_level=thinking_level),
            ),
        )
        usage = resp.usage_metadata
        in_t = getattr(usage, "prompt_token_count", 0) or 0
        out_t = (getattr(usage, "candidates_token_count", 0) or 0) + (getattr(usage, "thoughts_token_count", 0) or 0)
        p = SYNC_PRICING.get(model, {"in": 4.00, "out": 20.00})
        cost = (in_t / 1e6) * p["in"] + (out_t / 1e6) * p["out"]
        return json.loads(resp.text), cost
    except Exception as exc:
        if openrouter_key:
            print(f"  [FALLBACK -> OpenRouter] Gemini falhou ({str(exc)[:110]}). Alternando...", flush=True)
            return call_structured_llm(
                provider="openrouter",
                model=model,
                prompt=prompt,
                schema=schema,
                schema_name=schema_name,
                thinking_level=thinking_level,
                gemini_client=None,
                openrouter_key=openrouter_key,
            )
        raise
