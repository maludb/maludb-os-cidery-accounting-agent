"""One JSON-over-HTTP call (urllib), sorted into an answer, a refusal or an outage."""
import json
import urllib.error
import urllib.request

from .errors import Refused, Unavailable

USER_AGENT = "cidery-ledger/0.1"


class Answer:
    def __init__(self, status, body, headers):
        self.status, self.body, self.headers = status, body, headers


def call(method, url, body=None, headers=None, timeout=30, accept=(200, 201, 204), refuse=(400, 403, 404, 405, 409, 422)):
    """The decoded answer when the status is in `accept`; Refused for a status in `refuse` (with the service's own
    sentence); Unavailable for everything else (401 included: a credential is this installation's fault, not the event's)."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/json")
    request.add_header("User-Agent", USER_AGENT)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw, got = response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        status, raw, got = error.code, error.read(), dict(error.headers)
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise Unavailable(f"{_host(url)} did not answer: {getattr(error, 'reason', error)}") from None
    try:
        decoded = json.loads(raw) if raw.strip() else None
    except ValueError:
        decoded = None
    answer = Answer(status, decoded, got)
    if status in accept:
        return answer
    message = f"{_host(url)} answered {status}: {_sentence(decoded, raw)}"
    if status in refuse:
        error = Refused(message)
        error.answer = answer
        raise error
    raise Unavailable(message)


def _host(url):
    return url.split("//", 1)[-1].split("/", 1)[0]


def _sentence(decoded, raw):
    """The service's own words, wherever it keeps them (ours: error.message + fields; NetSuite: o:errorDetails)."""
    if isinstance(decoded, dict):
        error = decoded.get("error")
        if isinstance(error, dict):
            text = str(error.get("message") or error.get("code") or "")
            fields = error.get("fields")
            if isinstance(fields, dict) and fields:
                text += " (" + "; ".join(f"{k}: {v}" for k, v in fields.items()) + ")"
            return text
        details = decoded.get("o:errorDetails")
        if isinstance(details, list) and details:
            return "; ".join(str(d.get("detail", "")) for d in details if isinstance(d, dict))
        if decoded.get("title"):
            return str(decoded["title"])
    return raw[:300].decode("utf-8", "replace")
