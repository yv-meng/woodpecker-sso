"""Karakeep 适配器：/api/health 健康检查 + 书签/列表/标签/高亮/用户/登录 webhook 事件归一化。"""

import re

name = "karakeep"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/health" if base else ""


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
    if "highlight" in low:
        if any(w in low for w in ("delete", "remove")):
            return "highlight-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "highlight-created", "low"
        return "highlight-updated", "low"
    if "list" in low:
        if any(w in low for w in ("fail", "error")):
            return "list-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "list-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "list-created", "low"
        return "list-updated", "low"
    if "tag" in low:
        if any(w in low for w in ("delete", "remove", "detach")):
            return "tag-deleted", "medium"
        if any(w in low for w in ("create", "add", "attach", "new")):
            return "tag-created", "low"
        return "tag-updated", "low"
    if "feed" in low or "rss" in low:
        if any(w in low for w in ("fail", "error")):
            return "feed-error", "high"
        return "feed-updated", "low"
    if "backup" in low:
        if any(w in low for w in ("fail", "error")):
            return "backup-failed", "high"
        return "backup-created", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "register")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "bookmark" in low or "bookmark" in cat or "link" in low:
        if any(w in low for w in ("fail", "error")):
            return "bookmark-error", "high"
        if any(w in low for w in ("archive",)):
            return "bookmark-archived", "medium"
        if any(w in low for w in ("delete", "remove")):
            return "bookmark-deleted", "medium"
        if any(w in low for w in ("create", "add", "new", "save")):
            return "bookmark-created", "low"
        if any(w in low for w in ("crawl", "fetch", "scrape", "summar")):
            return "bookmark-crawled", "low"
        if any(w in low for w in ("update", "edit", "change", "favorite")):
            return "bookmark-updated", "low"
        return "bookmark-event", "medium"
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
        return {"source": "karakeep", "event": "unknown", "severity": "medium",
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
    bookmark = _dict(payload, "bookmark") or _dict(data, "bookmark")
    list_obj = _dict(payload, "list") or _dict(data, "list")
    tag_raw = payload.get("tag") if payload.get("tag") is not None else data.get("tag")
    highlight = _dict(payload, "highlight") or _dict(data, "highlight")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not bookmark and category.lower().startswith(("bookmark", "link")):
        bookmark = data or payload
    if not data:
        data = payload

    bm_title = _text(bookmark.get("title") or bookmark.get("name") or payload.get("title") or "", 140)
    bm_url = _text(bookmark.get("url") or bookmark.get("href") or payload.get("url") or data.get("url") or "", 200)
    bm_id = _text(bookmark.get("id") or payload.get("bookmark_id") or data.get("bookmark_id") or "", 60)
    list_name = _text(list_obj.get("name") or payload.get("list_name") or "", 120)
    tag_name = _text(tag_raw.get("name") if isinstance(tag_raw, dict) else (tag_raw or payload.get("tag_name") or data.get("tag_name") or ""), 80)
    hl_text = _text(highlight.get("text") or highlight.get("note") or "", 120)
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
    if family == "bookmark":
        title_label = bm_title or bm_url or bm_id or ident
    elif family == "list":
        title_label = list_name or ident
    elif family == "tag":
        title_label = tag_name or ident
    elif family == "highlight":
        title_label = hl_text or bm_title or ident
    else:
        title_label = actor or bm_title or bm_url or list_name or tag_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "bookmark":
        title_out = f"Karakeep bookmark {verb}: {title_label}"
        project = list_name or title_label
    elif family == "list":
        title_out = f"Karakeep list {verb}: {title_label}"
        project = title_label
    elif family == "tag":
        title_out = f"Karakeep tag {verb}: {title_label}"
        project = list_name or title_label
    elif family == "highlight":
        title_out = f"Karakeep highlight {verb}: {title_label}"
        project = bm_title or title_label
    elif event == "login-failed":
        title_out = f"Karakeep login failed: {actor or 'unknown user'}"
        project = actor or "Karakeep auth"
    elif event == "login-success":
        title_out = f"Karakeep login: {actor or 'unknown user'}"
        project = actor or "Karakeep auth"
    elif family == "user":
        title_out = f"Karakeep user {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"Karakeep {verb}: {title_label}"
        project = bm_title or list_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if bm_id:
        bits.append(f"bookmark={bm_id}")
    if bm_url and bm_url != title_label:
        bits.append(f"url={bm_url}")
    if list_name:
        bits.append(f"list={list_name}")
    if tag_name:
        bits.append(f"tag={tag_name}")
    if ident and ident != bm_id:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "karakeep",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": bm_url,
    }
