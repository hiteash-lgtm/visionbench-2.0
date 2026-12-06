"""Model providers. The provider boundary receives ONLY: stripped image pixels, the question, minimal output instructions.
No filenames, paths, CSVs, annotations, expected answers, DOM, prior answers or metadata cross this boundary."""
import base64
import hashlib
import http.client
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request

from . import raster

INSTRUCTION = "Answer the question about the image. Reply with only the final answer, no explanation."
SIM_FILE = os.path.join(os.path.dirname(__file__), "..", "fixtures", "private", "simulated-responses.json")

SUPPORTED_MODELS = {
    "gemini": ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"],
    "openai": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
}

MODELS = {
    "atlas": {"label": "Atlas (simulated)", "provider": "simulation"},
    "nova": {"label": "Nova (simulated)", "provider": "simulation"},
    "gemini": {
        "label": "Google Gemini (live)",
        "provider": "gemini",
        "env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-3.5-flash-lite",
    },
    "openai": {
        "label": "OpenAI (live)",
        "provider": "openai",
        "env": "OPENAI_API_KEY",
        "model_env": "OPENAI_MODEL",
        "default_model": "gpt-4o-mini",
    },
}

_MODEL_OVERRIDES = {}


def set_model_override(name, model_id):
    if name in SUPPORTED_MODELS and model_id in SUPPORTED_MODELS[name]:
        _MODEL_OVERRIDES[name] = model_id
    elif not model_id:
        _MODEL_OVERRIDES.pop(name, None)


def active_model(name):
    m = MODELS[name]
    if m["provider"] == "simulation":
        return name
    ovr = _MODEL_OVERRIDES.get(name)
    if ovr:
        return ovr
    env_val = os.environ.get(m["model_env"], "").strip()
    return env_val or m["default_model"]


class ProviderError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind  # 'timeout' | 'error' | 'unavailable'


def image_hash(png):
    return hashlib.sha256(png).hexdigest()


def build_payload(image_bytes, mime, question):
    """The ONLY structure sent over the provider boundary. Strips all image metadata first."""
    clean_bytes, clean_mime = raster.strip_image_metadata(image_bytes, mime)
    return {
        "image_b64": base64.b64encode(clean_bytes).decode(),
        "mime": clean_mime,
        "question": question,
        "instruction": INSTRUCTION,
    }


def status(name):
    m = MODELS[name]
    if m["provider"] == "simulation":
        return {
            "id": name,
            "label": m["label"],
            "live": False,
            "ready": True,
            "model": name,
            "supported_models": [name],
            "detail": "Offline simulation. Results are marked Simulated and excluded from live analytics.",
        }
    has = bool(os.environ.get(m["env"], "").strip())
    return {
        "id": name,
        "label": m["label"],
        "live": True,
        "ready": has,
        "model": active_model(name),
        "supported_models": SUPPORTED_MODELS[name],
        "detail": (
            "Connected via server environment variable."
            if has
            else f"Not connected: set {m['env']} in server environment (see .env.example) and restart."
        ),
    }


def _ssl_context():
    ctx = ssl.create_default_context()
    for env_key in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
        cafile = os.environ.get(env_key, "").strip()
        if cafile and os.path.isfile(cafile):
            ctx.load_verify_locations(cafile=cafile)
    if not ctx.cert_store_stats().get("x509_ca") and os.path.isfile("/etc/ssl/cert.pem"):
        ctx.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return ctx


def _safe_http_detail(err, secrets):
    try:
        raw = err.read().decode("utf-8", errors="replace")
        msg = (json.loads(raw).get("error") or {}).get("message", "")
    except Exception:
        return ""
    if not msg or any(s and s in msg for s in secrets):
        return ""
    return " " + msg.strip().splitlines()[0][:160]


def _post(url, headers, body, timeout):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers=dict({"Content-Type": "application/json"}, **headers),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        hint = {
            400: "bad request (check API key or model)",
            401: "key rejected",
            403: "key lacks access to this model",
            404: "model id not found",
            429: "rate limited, lower concurrency",
        }.get(e.code, "provider returned an error")
        detail = _safe_http_detail(e, headers.values())
        raise ProviderError("error", f"HTTP {e.code}: {hint}.{detail}")
    except (TimeoutError, socket.timeout):
        raise ProviderError("timeout", f"No response within {timeout}s.")
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(e).lower():
            raise ProviderError("timeout", f"No response within {timeout}s.")
        raise ProviderError("error", f"Network error: {reason}")


def _gemini(payload, timeout, transport):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = active_model("gemini")
    body = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": payload["mime"], "data": payload["image_b64"]}},
                {"text": payload["question"] + "\n" + payload["instruction"]},
            ]
        }],
        "generationConfig": {"temperature": 0},
    }
    r = (transport or _post)(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": key},
        body,
        timeout,
    )
    try:
        cand = r["candidates"][0]
        parts = cand["content"]["parts"]
        texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")]
        if not texts:
            texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
        out = "".join(texts).strip()
        if out:
            return out
        reason = cand.get("finishReason") or "empty"
        raise ProviderError("error", f"Gemini returned no text ({reason}).")
    except ProviderError:
        raise
    except (KeyError, IndexError, TypeError):
        raise ProviderError("error", "Gemini returned no text (possibly blocked).")


def _openai(payload, timeout, transport):
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = active_model("openai")
    body = {
        "model": model,
        "temperature": 0,
        "input": [{
            "role": "user",
            "content": [
                {"type": "input_text", "text": payload["question"] + "\n" + payload["instruction"]},
                {"type": "input_image", "image_url": f"data:{payload['mime']};base64,{payload['image_b64']}"},
            ],
        }],
    }
    r = (transport or _post)(
        "https://api.openai.com/v1/responses",
        {"Authorization": f"Bearer {key}"},
        body,
        timeout,
    )
    if r.get("output_text"):
        return r["output_text"]
    try:
        return r["output"][0]["content"][0]["text"]
    except (KeyError, IndexError):
        raise ProviderError("error", "OpenAI returned no text.")


def _sim_table():
    try:
        with open(SIM_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def _simulate(name, payload, seed):
    """Simulation adapter. Looks up scripted responses by (model, image hash, question).
    Unseen tasks answer only if an explicit seed is given (hash-derived, independent of any answer key)."""
    raw = base64.b64decode(payload["image_b64"])
    key = image_hash(raw) + "|" + payload["question"]
    table = _sim_table().get(name, {})
    if key in table:
        return table[key]
    if seed is None:
        raise ProviderError(
            "unavailable",
            "No scripted simulated response for this unseen task. Use human mode or enable seeded simulation.",
        )
    h = int(hashlib.sha256(f"{seed}|{name}|{key}".encode()).hexdigest(), 16)
    return str(h % 6)


def test_connection(name, timeout=15, transport=None):
    """Check provider readiness without fabricating mocks or leaking keys."""
    if name not in MODELS:
        raise ProviderError("error", f"Unknown provider '{name}'.")
    st = status(name)
    if not st["live"]:
        return {"ok": True, "provider": name, "simulated": True, "message": "Offline simulator ready."}
    if not st["ready"]:
        return {"ok": False, "provider": name, "simulated": False, "message": st["detail"]}
    # Verify minimal 16x16 white PNG ping
    tiny = raster.Canvas(16, 16).to_png()
    try:
        ask(name, tiny, "image/png", "Reply with ok.", timeout=timeout, transport=transport)
        return {"ok": True, "provider": name, "simulated": False, "model": st["model"], "message": f"Connected to {st['model']}."}
    except ProviderError as exc:
        return {"ok": False, "provider": name, "simulated": False, "model": st["model"], "message": str(exc)}


def ask(name, image_bytes, mime, question, timeout=30, seed=None, transport=None):
    """Stateless single request. Returns (raw_text, latency_ms, simulated)."""
    m = MODELS[name]
    payload = build_payload(image_bytes, mime, question)
    t0 = time.time()
    if m["provider"] == "simulation":
        raw = _simulate(name, payload, seed)
        return raw, int((time.time() - t0) * 1000) + 120, True
    if not os.environ.get(m["env"], "").strip():
        raise ProviderError("unavailable", f"{m['label']} is not connected: {m['env']} is not set on the server.")
    fn = _gemini if m["provider"] == "gemini" else _openai
    raw = fn(payload, timeout, transport)
    return raw, int((time.time() - t0) * 1000), False
