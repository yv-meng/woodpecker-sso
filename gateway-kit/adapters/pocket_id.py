"""Pocket-ID 适配器：/healthz 健康检查 + 用户/通行密钥/OIDC 客户端/API 密钥/登录 webhook 事件归一化。"""

import re

name = "pocket-id"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/healthz" if base else ""


def _text(value, limit: int = 240) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return s or "event"


def _classify(category: str, action: str, raw: str) -> tuple[str, str]:
    low = f"{category} {action} {raw}".lower()
    cat = (category or "").lower().strip()
    act = (action or "").lower().strip()
    if "login" in low or "auth" in low or "signin" in low:
        if any(w in low for w in ("fail", "invalid", "denied", "lock", "error")):
            return "login-failed", "high"
        return "login-success", "low"
    if "passkey" in low or "webauthn" in low:
        if any(w in low for w in ("fail", "error")):
            return "passkey-error", "high"
        if any(w in low for w in ("delete", "remove", "revoke")):
            return "passkey-deleted", "medium"
        if any(w in low for w in ("create", "add", "register", "new")):
            return "passkey-registered", "low"
        return "passkey-updated", "low"
    if "client" in low or "oidc" in low:
        if any(w in low for w in ("fail", "error")):
            return "client-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "client-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "client-created", "low"
        return "client-updated", "low"
    if "api" in low and ("key" in low or "token" in low):
        if any(w in low for w in ("delete", "remove", "revoke")):
            return "api-key-deleted", "medium"
        if any(w in low for w in ("create", "add", "new", "issue")):
            return "api-key-created", "low"
        return "api-key-updated", "low"
    if "backup" in low:
        if any(w in low for w in ("fail", "error")):
            return "backup-failed", "high"
        return "backup-created", "low"
    if "user" in low or "account" in low or "member" in low or "signup" in low or "register" in low:
        if any(w in low for w in ("fail", "error")):
            return "user-error", "high"
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "signup", "register")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "email" in low:
        if any(w in low for w in ("fail", "error")):
            return "email-error", "high"
        return "email-updated", "low"
    if "fail" in low or "error" in low:
        return "error", "high"
    return (_slug(raw or f"{cat}-{act}"), "medium")


def _dict(payload: dict, *keys):
    for key in keys:
        val = payload.get(key)
        if isinstance(val, dict):
            return val
    return {}


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "pocket-id", "event": "unknown", "severity": "medium",
                "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    category = _text(payload.get("type") or payload.get("category") or payload.get("resource") or "", 60)
    action = _text(payload.get("action") or payload.get("operation") or payload.get("verb") or "", 60)
    raw_single = ""
    for key in ("event", "eventName", "eventType", "name"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            raw_single = val.strip()
            break
    raw = ".".join(x for x in (category, action) if x) if (category and action) else (raw_single or category or action or "unknown")
    if not category and raw_single:
        parts = re.split(r"[._:\s/\-]+", raw_single)
        category = parts[0] if parts else ""
        action = parts[1] if len(parts) > 1 else ""

    data = _dict(payload, "data", "payload") or {}
    user = _dict(payload, "user") or _dict(data, "user")
    client = _dict(payload, "client", "oidcClient", "oidc_client") or _dict(data, "client")
    passkey = _dict(payload, "passkey", "credential") or _dict(data, "passkey")
    apikey = _dict(payload, "apiKey", "api_key", "token") or _dict(data, "apiKey", "api_key", "token")
    if isinstance(payload.get("user"), str):
        user = {"name": payload.get("user")}
    if not user and category.lower().startswith("user"):
        user = data or payload
    if not client and category.lower().startswith(("oidc", "client")):
        client = data or payload
    if not data:
        data = payload

    user_name = _text(user.get("name") or user.get("displayName") or user.get("username") or payload.get("user_name") or payload.get("username") or "")
    user_email = _text(user.get("email") or payload.get("email") or data.get("email") or "", 120)
    user_id = _text(user.get("id") or payload.get("user_id") or data.get("user_id") or "", 60)
    client_name = _text(client.get("name") or client.get("id") or payload.get("client_name") or payload.get("client_id") or data.get("client_name") or "", 120)
    client_id = _text(client.get("id") or client.get("clientId") or payload.get("client_id") or "", 80)
    passkey_name = _text(passkey.get("name") or passkey.get("displayName") or passkey.get("id") or "", 100)
    key_name = _text(apikey.get("name") or apikey.get("description") or apikey.get("id") or payload.get("key_name") or "", 100)
    actor_raw = payload.get("actor")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    actor = _text(actor_raw or payload.get("username") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or "", 60)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or "", 140)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "user":
        title_label = user_name or user_email or user_id or ident
    elif family == "client":
        title_label = client_name or client_id or ident
    elif family == "passkey":
        title_label = passkey_name or user_name or ident
    elif family == "api-key":
        title_label = key_name or ident
    else:
        title_label = actor or user_name or user_email or client_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "user":
        title_out = f"Pocket-ID user {verb}: {title_label}"
        project = title_label
    elif family == "client":
        title_out = f"Pocket-ID client {verb}: {title_label}"
        project = title_label
    elif family == "passkey":
        title_out = f"Pocket-ID passkey {verb}: {title_label}"
        project = user_name or title_label
    elif family == "api-key":
        title_out = f"Pocket-ID api key {verb}: {title_label}"
        project = title_label
    elif event == "login-failed":
        title_out = f"Pocket-ID login failed: {actor or user_name or 'unknown user'}"
        project = actor or user_name or "Pocket-ID auth"
    elif event == "login-success":
        title_out = f"Pocket-ID login: {actor or user_name or 'unknown user'}"
        project = actor or user_name or "Pocket-ID auth"
    else:
        title_out = f"Pocket-ID {verb}: {title_label}"
        project = title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if user_id:
        bits.append(f"user_id={user_id}")
    if user_email:
        bits.append(f"email={user_email}")
    if client_id:
        bits.append(f"client={client_id}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "pocket-id",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
