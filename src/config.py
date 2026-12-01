"""Configuration loading: YAML defaults + environment-variable overrides (secrets only live in env)."""
from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(os.getenv("RECOBEE_CONFIG", ROOT / "configs" / "config.yaml"))


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env loader (avoids an extra dependency). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def load_config() -> dict:
    _load_dotenv()
    cfg = yaml.safe_load(CONFIG_PATH.read_text())
    cfg["llm"]["provider"] = os.getenv("LLM_PROVIDER", cfg["llm"]["provider"])
    cfg["llm"]["bedrock_model_id"] = os.getenv("BEDROCK_MODEL_ID", cfg["llm"]["bedrock_model_id"])
    cfg["mongo"]["uri"] = os.getenv("MONGO_URI", "")
    for key, rel in cfg["paths"].items():
        p = ROOT / rel
        p.mkdir(parents=True, exist_ok=True)
        cfg["paths"][key] = p
    return cfg


def get_logger(name: str) -> logging.Logger:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return logging.getLogger(name)
