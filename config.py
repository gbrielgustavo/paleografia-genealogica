import os
import re
import unicodedata
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

DEFAULT_OCR_MODEL = "models/gemini-4-carbon"
DEFAULT_EXTRACT_MODEL = "models/gemini-4-hydrogen"
DEFAULT_RESOLVE_MODEL = "models/gemini-4-carbon"

BATCH_PRICING = {
    "models/gemini-4-carbon": {"in": 2.00, "out": 10.00},
    "models/gemini-4-hydrogen": {"in": 0.75, "out": 3.75},
    "models/gemini-4-neon": {"in": 1.50, "out": 7.50},
}

SYNC_PRICING = {
    "models/gemini-4-carbon": {"in": 4.00, "out": 20.00},
    "models/gemini-4-hydrogen": {"in": 1.50, "out": 7.50},
    "google/gemini-4-carbon": {"in": 4.00, "out": 20.00},
    "google/gemini-4-hydrogen": {"in": 1.50, "out": 7.50},
}

# Dicionário genérico de abreviações e variantes paleográficas lusófonas (sécs. XVII–XX)
ABBREV_MAP = {
    "alz": "alves",
    "alz~": "alves",
    "alves": "alves",
    "alvez": "alves",
    "roiz": "rodrigues",
    "rois": "rodrigues",
    "rodrz": "rodrigues",
    "ferr": "ferreira",
    "ferra": "ferreira",
    "ferreyra": "ferreira",
    "fran": "francisco",
    "franca": "francisca",
    "franco": "francisco",
    "ma": "maria",
    "soarez": "soares",
    "siqra": "siqueira",
    "siq": "siqueira",
    "ciqueira": "siqueira",
    "sequeira": "siqueira",
    "jezus": "jesus",
    "jez": "jesus",
    "joze": "jose",
    "ioze": "jose",
    "joam": "joao",
    "ioam": "joao",
    "manoel": "manuel",
    "mel": "manuel",
    "anna": "ana",
    "aguida": "agueda",
    "glz": "goncalves",
    "gonz": "goncalves",
    "frz": "fernandes",
    "miz": "martins",
    "ribr": "ribeiro",
    "ribo": "ribeiro",
    "ant": "antonio",
    "anto": "antonio",
    "joaqm": "joaquim",
    "pto": "pinto",
}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))


def slugify(name: str) -> str:
    stem = Path(name).stem
    norm = strip_accents(stem).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "_", norm).strip("_").lower()


def normalize_name_key(name: str) -> str:
    s = strip_accents(name or "").lower()
    s = re.sub(r"\[(?:rasgado|ilegivel)\]", " ", s)
    s = re.sub(r"\.(?=[a-z])", "", s)  # Siqr.a -> siqra, Fran.ca -> franca
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = []
    for tok in s.split():
        tok_clean = ABBREV_MAP.get(tok, tok)
        tok_clean = tok_clean.replace("ph", "f").replace("y", "i")
        tok_clean = re.sub(r"(.)\1+", r"\1", tok_clean)
        tokens.append(tok_clean)
    return " ".join(tokens).strip()


def strip_parenthetical_qualifiers(name: str) -> str:
    s = re.sub(r"\([^)]*\)", " ", name or "")
    s = re.sub(r"\[[^\]]*\]", " ", s)
    return normalize_name_key(s)


def extract_year(date_str: str) -> int | None:
    if not date_str:
        return None
    m = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", str(date_str))
    return int(m.group(1)) if m else None


def extract_age_years(age_text: str) -> int | None:
    if not age_text:
        return None
    m = re.search(r"\b(\d{1,3})\s*(?:ann?os?|anos?)\b", age_text.lower())
    if m:
        val = int(m.group(1))
        if 0 <= val <= 115:
            return val
    return None


def confidence_tier(score: int) -> str:
    if score >= 95:
        return "documentado"
    if score >= 70:
        return "provavel"
    if score >= 40:
        return "hipotetico"
    return "especulativo"


def load_env_key(key_name: str, search_dirs: list[Path] | None = None) -> str:
    dirs = search_dirs or [Path.cwd(), BASE_DIR, BASE_DIR.parent]
    for d in dirs:
        env_path = d / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == key_name:
                    return v.strip().strip('"').strip("'")
    val = os.environ.get(key_name)
    if not val:
        raise RuntimeError(f"Chave {key_name} não encontrada no .env nem nas variáveis de ambiente.")
    return val
