"""Homepage 适配器：/api/healthcheck 健康检查 + 服务/书签/小部件/用户/登录 webhook 事件归一化。"""

import re

name = "homepage"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/healthcheck" if base else ""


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
    if "service" in low or "app" in low or "widget" in low:
        if any(w in low for w in ("down", "fail", "error", "unreachable", "offline")):
            return "service-down", "high"
        if any(w in low for w in ("delete", "remove")):
            return "service-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "service-created", "low"
        if any(w in low for w in ("update", "edit", "change")):
            return "service-updated", "low"
        if re.search(r"\bup\b", low) or any(w in low for w in ("healthy", "online", "recover")):
            return "service-up", "low"
        return "service-event", "medium"
    if "bookmark" in low or "link" in low:
        if any(w in low for w in ("delete", "remove")):
            return "bookmark-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "bookmark-created", "low"
        return "bookmark-updated", "low"
    if "config" in low or "settings" in low:
        if any(w in low for w in ("fail", "error")):
            return "config-error", "high"
        return "config-updated", "low"
    if "user" in low or "account" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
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
        return {"source": "homepage", "event": "unknown", "severity": "medium",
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
    service = _dict(payload, "service", "app", "widget") or _dict(data, "service", "app", "widget")
    bookmark = _dict(payload, "bookmark", "link") or _dict(data, "bookmark", "link")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not service and category.lower().startswith(("service", "app", "widget")):
        service = data or payload
    if not data:
        data = payload

    svc_name = _text(service.get("name") or service.get("title") or payload.get("service_name") or data.get("service_name") or "", 120)
    svc_url = _text(service.get("url") or service.get("href") or payload.get("service_url") or "", 200)
    svc_group = _text(service.get("group") or payload.get("group") or "", 80)
    bm_name = _text(bookmark.get("name") or bookmark.get("title") or payload.get("bookmark_name") or "", 120)
    bm_url = _text(bookmark.get("url") or bookmark.get("href") or "", 200)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor and user_obj:
        actor = _text(user_obj.get("name") or user_obj.get("username") or user_obj.get("email") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or "", 60)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or "", 140)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "service":
        title_label = svc_name or svc_url or ident
    elif family == "bookmark":
        title_label = bm_name or bm_url or ident
    else:
        title_label = actor or svc_name or bm_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "service":
        title_out = f"Homepage service {verb}: {title_label}"
        project = svc_group or title_label
    elif family == "bookmark":
        title_out = f"Homepage bookmark {verb}: {title_label}"
        project = svc_group or title_label
    elif event == "login-failed":
        title_out = f"Homepage login failed: {actor or 'unknown user'}"
        project = actor or "Homepage auth"
    elif event == "login-success":
        title_out = f"Homepage login: {actor or 'unknown user'}"
        project = actor or "Homepage auth"
    elif family == "user":
        title_out = f"Homepage user {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"Homepage {verb}: {title_label}"
        project = svc_group or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if svc_url:
        bits.append(f"url={svc_url}")
    if bm_url:
        bits.append(f"url={bm_url}")
    if svc_group:
        bits.append(f"group={svc_group}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "homepage",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": svc_url or bm_url,
    }
