import importlib
import os
import sys
from pathlib import Path


def check_pkg(mod_name: str, pip_name: str) -> bool:
    try:
        importlib.import_module(mod_name)
        print(f"  [OK] Pacote '{pip_name}' instalado.")
        return True
    except ImportError:
        print(f"  [FALTA] Pacote '{pip_name}' não encontrado. Rode: pip install -r requirements.txt")
        return False


def read_env_keys(search_dirs: list[Path]) -> set[str]:
    found = set()
    for d in search_dirs:
        ep = d / ".env"
        if ep.exists():
            print(f"  [OK] Arquivo .env encontrado em: {ep}")
            for line in ep.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                val = v.strip()
                if val and not val.startswith("cole_aqui_"):
                    found.add(k.strip())
        txt_ep = d / ".env.txt"
        if txt_ep.exists():
            print(f"  [AVISO] Encontrado '{txt_ep.name}'! Renomeie para '.env' (sem .txt).")
    for k in ("GEMINI_API_KEY", "OPENROUTERKEY", "OPENROUTER_API_KEY"):
        if os.environ.get(k):
            found.add(k)
    return found


def main() -> None:
    cwd = Path.cwd()
    repo_root = Path(__file__).resolve().parents[4]
    print("=== DIAGNÓSTICO DO AMBIENTE (PALEOGRAFIA & GENEALOGIA) ===")
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")

    pkgs_ok = all([
        check_pkg("fitz", "pymupdf"),
        check_pkg("PIL", "pillow"),
        check_pkg("requests", "requests"),
        check_pkg("google.genai", "google-genai"),
    ])

    keys = read_env_keys(list(dict.fromkeys([cwd, repo_root, cwd.parent])))
    has_gemini = "GEMINI_API_KEY" in keys
    has_or = ("OPENROUTERKEY" in keys) or ("OPENROUTER_API_KEY" in keys)
    print(f"  GEMINI_API_KEY : {'[OK] configurada' if has_gemini else '[FALTA]'}")
    print(f"  OPENROUTERKEY  : {'[OK] configurada (opcional/fallback)' if has_or else '[AUSENTE - opcional]'}")

    pipe_path = repo_root / "pipeline.py"
    print(f"  pipeline.py    : {'[OK] encontrado em ' + str(pipe_path) if pipe_path.exists() else '[AVISO] não encontrado'}")

    pdf_dirs = list(dict.fromkeys([cwd / "entrada", repo_root / "entrada", cwd, cwd / "pdfs", repo_root / "pdfs"]))
    pdfs = []
    for d in pdf_dirs:
        if d.exists():
            pdfs.extend([
                p for p in sorted(d.glob("*.pdf"))
                if "-compressed" not in p.stem.lower()
                and not p.stem.lower().endswith("_comparativo")
                and p.name.lower() != "benchmark_comparativo.pdf"
            ])
    pdfs = list(dict.fromkeys(pdfs))
    if pdfs:
        print(f"  PDFs detectados: {len(pdfs)} arquivo(s) (ex.: {pdfs[0].name}).")
    else:
        print("  PDFs detectados: 0 arquivo(s) — coloque seus PDFs na pasta entrada/ antes de executar.")
    if pkgs_ok and has_gemini:
        print("\nTudo pronto para executar o pipeline!")
    else:
        print("\nAjuste os itens marcados com [FALTA] seguindo references/guia-iniciante.md.")


if __name__ == "__main__":
    main()
