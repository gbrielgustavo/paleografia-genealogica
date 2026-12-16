import argparse
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config import DEFAULT_EXTRACT_MODEL, DEFAULT_OCR_MODEL, DEFAULT_RESOLVE_MODEL
from llm_client import get_clients
from step1_ocr import run_ocr_step
from step2_extract import run_extraction_step
from step4_passes import run_passes_step


def parse_int_list(raw: str) -> list[int]:
    out = []
    for part in raw.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return sorted(set(out))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Orquestrador Genérico: OCR em Batch + Extração Genealógica + 4 Passes Progressivos"
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=BASE_DIR / "entrada",
        help="Pasta com os PDFs de entrada (padrão: entrada/)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BASE_DIR / "saida",
        help="Pasta de saída do projeto (padrão: saida/)",
    )
    parser.add_argument(
        "--context",
        default="inventários post-mortem e autos históricos em língua portuguesa, séculos XVII–XX",
        help="Contexto histórico/linguístico genérico injetado nos prompts",
    )
    parser.add_argument(
        "--steps",
        default="ocr,extract,passes",
        help="Etapas a executar separadas por vírgula: ocr,extract,passes (ex.: --steps passes)",
    )
    parser.add_argument(
        "--passes",
        default="1-4",
        help="Passes progressivos a executar na etapa 'passes' (ex.: 1-4 ou 3,4)",
    )
    parser.add_argument("--provider", choices=["gemini", "openrouter"], default="gemini", help="Provedor para a etapa 'passes'")
    parser.add_argument("--ocr-model", default=DEFAULT_OCR_MODEL, help="Modelo Batch para OCR")
    parser.add_argument("--extract-model", default=DEFAULT_EXTRACT_MODEL, help="Modelo Batch para Extração (Estágio 1)")
    parser.add_argument("--resolve-model", default=DEFAULT_RESOLVE_MODEL, help="Modelo para Consolidação/Auditoria (Passes 1–3)")
    parser.add_argument("--dpi", type=int, default=300, help="DPI de extração de imagens para OCR")
    parser.add_argument("--batch-size", type=int, default=10, help="Páginas por lote na Batch API de OCR")
    parser.add_argument("--window-size", type=int, default=8, help="Páginas por janela de extração")
    parser.add_argument("--overlap", type=int, default=2, help="Sobreposição entre janelas")
    parser.add_argument("--max-budget-ocr", type=float, default=10.0, help="Teto de segurança (USD) para OCR")
    parser.add_argument("--max-budget-extract", type=float, default=5.0, help="Teto de segurança (USD) para Extração")
    parser.add_argument("--include-compressed", action="store_true", help="Não ignorar arquivos *-compressed.pdf")
    parser.add_argument("--only-export", action="store_true", help="Re-exportar HTML/MD/GED/Diffs a partir dos caches sem chamar LLM")

    args = parser.parse_args()
    steps = {s.strip().lower() for s in args.steps.split(",") if s.strip()}
    passes = parse_int_list(args.passes)

    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    env_dirs = [Path.cwd(), input_dir, output_dir, BASE_DIR, BASE_DIR.parent]

    gemini_client, openrouter_key = (None, None)
    if not args.only_export:
        need_gemini = ("ocr" in steps) or ("extract" in steps) or ("passes" in steps and args.provider == "gemini")
        prov = "gemini" if need_gemini else "openrouter"
        gemini_client, openrouter_key = get_clients(prov, env_dirs=env_dirs)

    if "ocr" in steps:
        run_ocr_step(
            input_dir=input_dir,
            output_dir=output_dir,
            gemini_client=gemini_client,
            context=args.context,
            model=args.ocr_model,
            dpi=args.dpi,
            batch_size=args.batch_size,
            max_budget=args.max_budget_ocr,
            include_compressed=args.include_compressed,
        )

    if "extract" in steps:
        run_extraction_step(
            output_dir=output_dir,
            gemini_client=gemini_client,
            context=args.context,
            model=args.extract_model,
            window_size=args.window_size,
            overlap=args.overlap,
            max_budget=args.max_budget_extract,
        )

    if "passes" in steps:
        run_passes_step(
            output_dir=output_dir,
            provider=args.provider,
            model=args.resolve_model,
            gemini_client=gemini_client,
            openrouter_key=openrouter_key,
            context=args.context,
            passes_to_run=passes,
            only_export=args.only_export,
        )

    print(f"\n[PIPELINE CONCLUÍDO] Resultados salvos em: {output_dir}")


if __name__ == "__main__":
    main()
