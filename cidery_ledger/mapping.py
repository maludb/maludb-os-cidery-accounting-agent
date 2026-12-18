"""The account mapping: which account of this ledger each of the Cidery's account roles is kept in, and which of the
ledger's dimensions a Cidery premises is. Proposed by `mapping propose`, read and corrected by the agent with the
company's accountant, and APPROVED BY A PERSON — no journal is sent on a mapping nobody approved, and any change
after approval needs approving again."""
import datetime
import hashlib
import json
import re

from . import config
from .errors import Setup

WORD = re.compile(r"[a-z0-9]+")
NOISE = {"and", "of", "the", "inventory", "account", "accounts"}


def path():
    return config.home() / "mapping.json"


def load():
    if not path().exists():
        return {"ledger": None, "accounts": {}, "premises": {}, "approved": None}
    data = json.loads(path().read_text())
    for key, default in (("accounts", {}), ("premises", {}), ("approved", None)):
        data.setdefault(key, default)
    return data


def save(data):
    path().parent.mkdir(parents=True, exist_ok=True)
    temporary = path().with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temporary.replace(path())


def digest(data):
    """What an approval covers: every role's account and every premises' dimensions."""
    core = {"ledger": data.get("ledger"), "accounts": {r: (a or {}).get("account") for r, a in data["accounts"].items()}, "premises": data["premises"]}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def approved(data):
    return bool(data.get("approved")) and data["approved"].get("digest") == digest(data)


def approve(data, by):
    data["approved"] = {"by": by, "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "digest": digest(data)}


def _words(text):
    return {w for w in WORD.findall((text or "").lower()) if w not in NOISE}


def propose(data, ledger_name, roles, chart):
    """Fill in every role that has no account yet: the suggested number when the ledger has it under a fitting type,
    else the best-named account of the role's type, else nothing. What is already set is left alone. Returns the
    roles it filled."""
    data["ledger"] = ledger_name
    by_code = {a["code"]: a for a in chart}
    filled = []
    for role in roles:
        if (data["accounts"].get(role["role"]) or {}).get("account"):
            continue
        choice, how = None, "none"
        if not chart:                                   # a ledger that cannot be asked: the suggestion stands until someone says otherwise
            choice, how = {"code": role["suggested_code"], "name": role["name"]}, "suggested"
        else:
            same = by_code.get(role["suggested_code"])
            if same is not None and same["type"] in (None, role["account_type"]):
                choice, how = same, "code"
            else:
                want, best = _words(role["name"]), 0.0
                for account in chart:
                    have = _words(account["name"])
                    score = len(want & have) / max(1, len(want | have))
                    if account["type"] == role["account_type"] and score > best and score >= 0.5:
                        choice, how, best = account, "name", score
        data["accounts"][role["role"]] = {"account": choice["code"] if choice else None, "name": choice["name"] if choice else None, "how": how}
        filled.append(role["role"])
    return filled


def review(data, roles, chart):
    """One row per role, with what is wrong with it: [{'role', 'name', 'type', 'used', 'account', 'account_name', 'how',
    'problems': [..] (it cannot be sent), 'warnings': [..] (a person should look)}]."""
    by_code = {a["code"]: a for a in chart}
    shared = {}
    for role, entry in data["accounts"].items():
        if (entry or {}).get("account"):
            shared.setdefault(entry["account"], []).append(role)
    rows = []
    for role in roles:
        entry = data["accounts"].get(role["role"]) or {}
        code, problems, warnings = entry.get("account"), [], []
        account = by_code.get(code)
        if not code:
            problems.append("no account")
        elif chart and account is None:
            problems.append(f"the ledger has no account {code}")
        elif account is not None:
            if account["type"] and account["type"] != role["account_type"]:
                warnings.append(f"the ledger keeps {code} as {account['type']}; the role is {role['account_type']}")
            if account["control"] and role["role"] not in ("accounts_receivable", "accounts_payable"):
                warnings.append(f"{code} is a control account")
        if code and len(shared.get(code, [])) > 1:
            warnings.append("shares its account with " + ", ".join(r for r in shared[code] if r != role["role"]))
        if entry.get("how") == "name":
            warnings.append("matched by name only")
        rows.append({"role": role["role"], "name": role["name"], "type": role["account_type"], "used": role.get("used", False), "account": code,
                     "account_name": (account or {}).get("name") or entry.get("name"), "how": entry.get("how"), "problems": problems, "warnings": warnings})
    return rows


def resolve(data, payload):
    """role -> account code for every role a journal's lines name, and the premises' dimensions; Setup when the mapping
    is not approved or does not cover the journal."""
    if not approved(data):
        raise Setup("the account mapping is not approved" + (" (it changed after it was approved)" if data.get("approved") else ""))
    accounts = {}
    for line in payload["lines"]:
        code = (data["accounts"].get(line["role"]) or {}).get("account")
        if not code:
            raise Setup(f"the mapping has no account for the role {line['role']}")
        accounts[line["role"]] = code
    premises = data["premises"].get(str((payload.get("premises") or {}).get("id")), {})
    return accounts, premises
