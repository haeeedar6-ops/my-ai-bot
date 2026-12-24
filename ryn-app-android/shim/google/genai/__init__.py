"""بديل خفيف لمكتبة google-genai على أندرويد: REST عبر requests.
المكتبة الأصلية بتحتاج pydantic-core وما إلها نسخة أندرويد."""
import base64
import re

import requests

from . import errors, types

_BASE = "https://generativelanguage.googleapis.com/"


def _camel(k):
    head, *rest = k.split("_")
    return head + "".join(w.title() for w in rest)


def _json(v):
    if isinstance(v, types._Obj):
        v = v.__dict__
    if isinstance(v, dict):
        return {_camel(k): _json(x) for k, x in v.items() if x is not None}
    if isinstance(v, (list, tuple)):
        return [_json(x) for x in v]
    if isinstance(v, (bytes, bytearray)):
        return base64.b64encode(v).decode("ascii")
    return v


def _wrap(v, key=""):
    if isinstance(v, dict):
        return types._Obj(**{re.sub(r"([A-Z])", lambda m: "_" + m.group(1).lower(), k): _wrap(x, k) for k, x in v.items()})
    if isinstance(v, list):
        return [_wrap(x) for x in v]
    if key == "data" and isinstance(v, str):
        return base64.b64decode(v)
    return v


def _contents(c):
    if isinstance(c, str):
        return [{"role": "user", "parts": [{"text": c}]}]
    items = c if isinstance(c, (list, tuple)) else [c]
    out, loose = [], []
    for it in items:
        if isinstance(it, types.Content):
            out.append(_json(it))
        elif isinstance(it, str):
            loose.append({"text": it})
        else:
            loose.append(_json(it))
    if loose:
        out.append({"role": "user", "parts": loose})
    return out


class _Response(types._Obj):
    @property
    def text(self):
        try:
            parts = self.candidates[0].content.parts
            return "".join(p.text for p in parts if p.text and not p.thought) or None
        except (TypeError, IndexError, AttributeError):
            return None


class _Models:
    def __init__(self, client):
        self._c = client

    def generate_content(self, model, contents, config=None):
        cfg = dict(config.__dict__) if config is not None else {}
        http = cfg.pop("http_options", None) or self._c.http_options
        body = {"contents": _contents(contents)}
        system = cfg.pop("system_instruction", None)
        if system:
            body["systemInstruction"] = {"parts": [{"text": str(system)}]}
        tools = cfg.pop("tools", None)
        if tools:
            body["tools"] = _json(tools)
        gen = _json(cfg)
        if gen:
            body["generationConfig"] = gen
        name = model[7:] if model.startswith("models/") else model
        data = self._c.request("POST", "models/%s:generateContent" % name, http, json=body)
        return _Response(**_wrap(data).__dict__)

    def list(self):
        data = self._c.request("GET", "models?pageSize=1000", None)
        return [types._Obj(name=m.get("name", ""), supported_actions=m.get("supportedGenerationMethods", []))
                for m in data.get("models", [])]


class Client:
    def __init__(self, api_key=None, http_options=None):
        if isinstance(http_options, dict):
            http_options = types.HttpOptions(**http_options)
        self.api_key = api_key
        self.http_options = http_options
        self.models = _Models(self)

    def request(self, method, path, http, **kw):
        version = (self.http_options and self.http_options.api_version) or "v1beta"
        ms = (http and http.timeout) or 60000
        try:
            r = requests.request(method, _BASE + version + "/" + path,
                                 headers={"x-goog-api-key": self.api_key or ""}, timeout=ms / 1000.0, **kw)
        except requests.RequestException as e:
            raise errors.APIError(0, "network error: %s" % type(e).__name__)
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["message"]
                status = r.json()["error"].get("status", "")
            except Exception:
                msg, status = r.text[:300], ""
            cls = errors.ClientError if r.status_code < 500 else errors.ServerError
            raise cls(r.status_code, ("%s %s" % (status, msg)).strip())
        return r.json()
