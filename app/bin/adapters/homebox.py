"""HomeBox 适配器：/api/v1/status 健康检查 + 物品/位置/标签/维护/附件/用户/登录 webhook 事件归一化。"""

import re

name = "homebox"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/v1/status" if base else ""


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
    if "maintenance" in low:
        if any(w in low for w in ("fail", "error")):
            return "maintenance-error", "high"
        if any(w in low for w in ("complete", "done", "finish")):
            return "maintenance-completed", "low"
        if any(w in low for w in ("delete", "remove")):
            return "maintenance-deleted", "medium"
        if any(w in low for w in ("create", "add", "new", "schedule")):
            return "maintenance-created", "low"
        return "maintenance-updated", "low"
    if "attachment" in low or "photo" in low:
        if any(w in low for w in ("fail", "error")):
            return "attachment-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "attachment-deleted", "medium"
        return "attachment-created", "low"
    if "location" in low or "place" in low or "area" in low:
        if any(w in low for w in ("delete", "remove")):
            return "location-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "location-created", "low"
        return "location-updated", "low"
    if "label" in low or "tag" in low:
        if any(w in low for w in ("delete", "remove")):
            return "label-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "label-created", "low"
        return "label-updated", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "group" in low or "household" in low:
        if any(w in low for w in ("delete", "remove")):
            return "group-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "group-created", "medium"
        return "group-updated", "low"
    if "item" in low or "asset" in low or "inventory" in low:
        if any(w in low for w in ("fail", "error")):
            return "item-error", "high"
        if any(w in low for w in ("delete", "remove", "archive")):
            return "item-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "item-created", "low"
        if any(w in low for w in ("update", "edit", "change", "move")):
            return "item-updated", "low"
        return "item-event", "medium"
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
        return {"source": "homebox", "event": "unknown", "severity": "medium",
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
        parts = re.split(r"[._:\s/]+", raw_single)
        category = parts[0] if parts else ""
        action = parts[1] if len(parts) > 1 else ""

    data = _dict(payload, "data", "payload") or {}
    item = _dict(payload, "item", "asset") or _dict(data, "item", "asset")
    loc = _dict(payload, "location", "place")
    label = _dict(payload, "label", "tag")
    maint = _dict(payload, "maintenance")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not item and category.lower().startswith(("item", "asset", "inventory")):
        item = data or payload
    if not data:
        data = payload

    item_name = _text(item.get("name") or item.get("title") or payload.get("item_name") or data.get("name") or "", 140)
    item_id = _text(item.get("id") or payload.get("item_id") or data.get("item_id") or "", 60)
    loc_name_raw = payload.get("location") if isinstance(payload.get("location"), str) else None
    loc_name = _text(loc.get("name") or loc_name_raw or item.get("location") or item.get("locationName") or payload.get("location_name") or "", 120)
    label_name_raw = payload.get("label") if isinstance(payload.get("label"), str) else None
    label_name = _text(label.get("name") or label_name_raw or payload.get("label_name") or "", 100)
    maint_name = _text(maint.get("name") or maint.get("title") or payload.get("maintenance_name") or "", 120)
    maint_date = _text(maint.get("scheduledDate") or maint.get("scheduled_date") or maint.get("date") or payload.get("scheduledDate") or "", 40)
    quantity = item.get("quantity") if "quantity" in item else payload.get("quantity")
    ident = _text(payload.get("id") or data.get("id") or item_id or "", 60)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor and user_obj:
        actor = _text(user_obj.get("name") or user_obj.get("username") or user_obj.get("email") or "", 80)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or data.get("message") or "", 140)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "item":
        title_label = item_name or item_id
    elif family == "location":
        title_label = loc_name or ident
    elif family == "label":
        title_label = label_name or ident
    elif family == "maintenance":
        title_label = maint_name or ident
    elif family == "attachment":
        title_label = item_name or ident
    else:
        title_label = actor or item_name or loc_name or label_name or maint_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "item":
        title_out = f"HomeBox item {verb}: {title_label}"
        project = loc_name or title_label
    elif family == "location":
        title_out = f"HomeBox location {verb}: {title_label}"
        project = title_label
    elif family == "label":
        title_out = f"HomeBox label {verb}: {title_label}"
        project = title_label
    elif family == "maintenance":
        title_out = f"HomeBox maintenance {verb}: {title_label}"
        project = title_label
    elif family == "attachment":
        title_out = f"HomeBox attachment {verb}: {title_label}"
        project = item_name or title_label
    elif event == "login-failed":
        title_out = f"HomeBox login failed: {actor or 'unknown user'}"
        project = actor or "HomeBox auth"
    elif event == "login-success":
        title_out = f"HomeBox login: {actor or 'unknown user'}"
        project = actor or "HomeBox auth"
    elif family in ("user", "group"):
        title_out = f"HomeBox {family} {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"HomeBox {verb}: {title_label}"
        project = loc_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if item_id:
        bits.append(f"item={item_id}")
    if ident and ident != item_id:
        bits.append(f"id={ident}")
    if loc_name:
        bits.append(f"location={loc_name}")
    if label_name:
        bits.append(f"label={label_name}")
    if maint_date:
        bits.append(f"date={maint_date}")
    if quantity is not None:
        bits.append(f"qty={quantity}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "homebox",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
