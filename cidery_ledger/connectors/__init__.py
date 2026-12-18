"""The connectors this agent carries. To add one: a module here with a Ledger subclass, and a line below
(docs/connectors.md)."""
from ..errors import Setup

AVAILABLE = {
    "maluos": ("maluos", "MaluOS", "the MaluOS General Ledger (its application API)"),
    "netsuite": ("netsuite", "NetSuite", "Oracle NetSuite (the REST record API, token-based authentication)"),
    "export": ("journal_export", "JournalExport", "files to import by hand: journals.csv and parties.csv"),
}


def open_ledger(settings):
    key = settings.get("LEDGER", "").strip().lower()
    if key not in AVAILABLE:
        raise Setup("LEDGER names the ledger: " + ", ".join(sorted(AVAILABLE)) + ("." if key == "" else f" — not '{key}'."))
    module, cls, _ = AVAILABLE[key]
    return getattr(__import__(f"{__name__}.{module}", fromlist=[cls]), cls)(settings)
