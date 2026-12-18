"""Where this installation keeps its settings, its account mapping and its log.

The directory is $CIDERY_LEDGER_HOME, else ./config beside the code when it holds a ledger.env, else
~/.config/cidery-ledger. ledger.env is KEY=value lines (mode 600: it holds two tokens); the environment wins over it."""
import os
from pathlib import Path

from .errors import Setup

ROOT = Path(__file__).resolve().parent.parent


def home():
    if os.environ.get("CIDERY_LEDGER_HOME"):
        return Path(os.environ["CIDERY_LEDGER_HOME"])
    if (ROOT / "config" / "ledger.env").exists():
        return ROOT / "config"
    return Path.home() / ".config" / "cidery-ledger"


def load():
    settings = {}
    path = home() / "ledger.env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            settings[key.strip()] = value
    for key, value in os.environ.items():
        if key.startswith(("CIDERY_", "LEDGER", "MALUOS_", "NETSUITE_", "EXPORT_")):
            settings[key] = value
    return settings


def need(settings, key):
    value = settings.get(key, "").strip()
    if value == "":
        raise Setup(f"{key} is not set in {home() / 'ledger.env'}.")
    return value
