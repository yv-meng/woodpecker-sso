"""Memos 适配器：/healthz 健康检查 + 笔记/评论/用户/资源/标签/登录 webhook 事件归一化。"""

import re

name = "memos"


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
    if "comment" in low:
        if any(w in low for w in ("fail", "error")):
            return "comment-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "comment-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "comment-created", "low"
        return "comment-updated", "low"
    if "resource" in low or "attachment" in low:
        if any(w in low for w in ("fail", "error")):
            return "resource-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "resource-deleted", "medium"
        return "resource-created", "low"
    if "tag" in low:
        if any(w in low for w in ("delete", "remove")):
            return "tag-deleted", "medium"
        return "tag-created", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "memo" in low or "note" in low:
        if any(w in low for w in ("fail", "error")):
            return "memo-error", "high"
        if any(w in low for w in ("delete", "remove", "archive")):
            return "memo-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "memo-created", "low"
        if any(w in low for w in ("update", "edit", "change")):
            return "memo-updated", "low"
        return "memo-event", "medium"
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
        return {"source": "memos", "event": "unknown", "severity": "medium",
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
    memo = _dict(payload, "memo", "note") or _dict(data, "memo", "note")
    comment = _dict(payload, "comment")
    resource = _dict(payload, "resource", "attachment")
    tag_raw = payload.get("tag") if payload.get("tag") is not None else data.get("tag")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not memo and category.lower().startswith(("memo", "note")):
        memo = data or payload
    if not data:
        data = payload

    memo_id = _text(memo.get("id") or payload.get("memo_id") or payload.get("memoId") or data.get("memo_id") or "", 60)
    content = _text(memo.get("content") or memo.get("title") or payload.get("content") or data.get("content") or "", 140)
    visibility = _text(memo.get("visibility") or payload.get("visibility") or data.get("visibility") or "", 40)
    comment_content = _text(comment.get("content") or payload.get("content") or "", 140)
    comment_id = _text(comment.get("id") or "", 60)
    resource_name = _text(resource.get("filename") or resource.get("name") or "", 120)
    tag_name = _text(tag_raw.get("name") if isinstance(tag_raw, dict) else (tag_raw or payload.get("tag_name") or data.get("tag") or ""), 80)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor and user_obj:
        actor = _text(user_obj.get("name") or user_obj.get("username") or user_obj.get("nickname") or user_obj.get("email") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or user_obj.get("id") or "", 60)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or data.get("message") or "", 140)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "memo":
        label = content or memo_id
    elif family == "comment":
        label = comment_content or comment_id
    elif family == "resource":
        label = resource_name or ident
    elif family == "tag":
        label = tag_name or ident
    else:
        label = actor or content or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "memo":
        title_out = f"Memos memo {verb}: {label}"
        project = label
    elif family == "comment":
        title_out = f"Memos comment {verb}: {label}"
        project = memo_id or label
    elif family == "resource":
        title_out = f"Memos resource {verb}: {label}"
        project = label
    elif family == "tag":
        title_out = f"Memos tag {verb}: {label}"
        project = label
    elif event == "login-failed":
        title_out = f"Memos login failed: {actor or 'unknown user'}"
        project = actor or "Memos auth"
    elif event == "login-success":
        title_out = f"Memos login: {actor or 'unknown user'}"
        project = actor or "Memos auth"
    elif family == "user":
        title_out = f"Memos user {verb}: {actor or ident or label}"
        project = actor or ident or label
    else:
        title_out = f"Memos {verb}: {label}"
        project = label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if memo_id:
        bits.append(f"memo={memo_id}")
    if ident:
        bits.append(f"id={ident}")
    if visibility:
        bits.append(f"visibility={visibility}")
    if comment_id:
        bits.append(f"comment={comment_id}")
    if tag_name:
        bits.append(f"tag={tag_name}")
    if resource_name:
        bits.append(f"resource={resource_name}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "memos",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
