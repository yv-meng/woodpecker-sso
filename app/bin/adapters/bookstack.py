"""BookStack 适配器：/status 健康检查 + 页面/章节/书籍/书架/用户/登录 webhook 事件归一化。"""

import re

name = "bookstack"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/status" if base else ""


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
    if "bookshelf" in low or "shelf" in low:
        if any(w in low for w in ("fail", "error")):
            return "bookshelf-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "bookshelf-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "bookshelf-created", "low"
        return "bookshelf-updated", "low"
    if "chapter" in low:
        if any(w in low for w in ("fail", "error")):
            return "chapter-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "chapter-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "chapter-created", "low"
        return "chapter-updated", "low"
    if "page" in low:
        if any(w in low for w in ("fail", "error")):
            return "page-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "page-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "page-created", "low"
        if any(w in low for w in ("move",)):
            return "page-moved", "low"
        return "page-updated", "low"
    if "book" in low:
        if any(w in low for w in ("fail", "error")):
            return "book-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "book-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "book-created", "low"
        return "book-updated", "low"
    if "attachment" in low or "image" in low:
        if any(w in low for w in ("fail", "error")):
            return "attachment-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "attachment-deleted", "medium"
        return "attachment-created", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "register")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "audit" in low or "security" in low:
        return "audit-event", "medium"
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
        return {"source": "bookstack", "event": "unknown", "severity": "medium",
                "title": str(payload)[:120], "body": "", "project": "", "actor": "", "url": ""}

    raw_single = ""
    for key in ("event", "eventName", "eventType", "type", "name"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            raw_single = val.strip()
            break
    # BookStack webhook events: page_create / page_update / page_delete / chapter_create / book_update ...
    parts = [x for x in re.split(r"[._:\s/\-]+", raw_single) if x]
    category = _text(payload.get("category") or (parts[0] if parts else ""), 60)
    action = _text(payload.get("action") or (parts[1] if len(parts) > 1 else ""), 60)
    if payload.get("type") and payload.get("action"):
        category = _text(payload.get("type"), 60)
        action = _text(payload.get("action"), 60)
    raw = raw_single or ".".join(x for x in (category, action) if x) or "unknown"

    data = _dict(payload, "data", "payload") or {}
    page = _dict(payload, "page") or _dict(data, "page")
    chapter = _dict(payload, "chapter") or _dict(data, "chapter")
    book = _dict(payload, "book") or _dict(data, "book")
    shelf = _dict(payload, "bookshelf", "shelf") or _dict(data, "bookshelf", "shelf")
    if not page and category.lower().startswith("page"):
        page = data or payload
    if not chapter and category.lower().startswith("chapter"):
        chapter = data or payload
    if not book and category.lower().startswith("book"):
        book = data or payload
    if not data:
        data = payload

    page_name = _text(page.get("title") or page.get("name") or payload.get("page_title") or "", 140)
    page_id = _text(page.get("id") or payload.get("page_id") or "", 60)
    chapter_name = _text(chapter.get("title") or chapter.get("name") or payload.get("chapter_title") or "", 140)
    book_name = _text(book.get("title") or book.get("name") or payload.get("book_title") or "", 140)
    shelf_name = _text(shelf.get("title") or shelf.get("name") or payload.get("bookshelf_title") or "", 120)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor:
        tb = payload.get("triggered_by") if isinstance(payload.get("triggered_by"), dict) else (data.get("triggered_by") if isinstance(data.get("triggered_by"), dict) else {})
        if tb:
            actor = _text(tb.get("name") or tb.get("email") or tb.get("username") or "", 80)
    if not actor and isinstance(payload.get("user"), dict):
        u = payload["user"]
        actor = _text(u.get("name") or u.get("email") or u.get("username") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or page_id or "", 60)
    url = _text(page.get("url") or payload.get("url") or "", 200)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or "", 140)

    event, severity = _classify(category, action, raw)
    family = event.split("-")[0]
    if family not in ("login", "user", "audit", "error") and "-" in event and event.endswith("-event"):
        family = event[:-6]
    if family in ("login", "user", "audit", "error"):
        verb = event.split("-")[-1]
    else:
        verb = event[len(family) + 1:] if event.startswith(family + "-") else event
    if family == "page":
        title_label = page_name or page_id or ident
    elif family == "chapter":
        title_label = chapter_name or ident
    elif family == "book":
        title_label = book_name or ident
    elif family == "bookshelf":
        title_label = shelf_name or ident
    else:
        title_label = actor or page_name or book_name or chapter_name or shelf_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family in ("page", "chapter", "book", "bookshelf"):
        title_out = f"BookStack {family} {verb}: {title_label}"
        project = book_name or shelf_name or title_label
    elif event == "login-failed":
        title_out = f"BookStack login failed: {actor or 'unknown user'}"
        project = actor or "BookStack auth"
    elif event == "login-success":
        title_out = f"BookStack login: {actor or 'unknown user'}"
        project = actor or "BookStack auth"
    elif family == "user":
        title_out = f"BookStack user {verb}: {title_label}"
        project = title_label
    elif family in ("attachment", "audit"):
        title_out = f"BookStack {family} {verb}: {title_label}"
        project = page_name or title_label
    else:
        title_out = f"BookStack {verb}: {title_label}"
        project = book_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if page_id:
        bits.append(f"page={page_id}")
    if chapter_name:
        bits.append(f"chapter={chapter_name}")
    if book_name:
        bits.append(f"book={book_name}")
    if shelf_name:
        bits.append(f"bookshelf={shelf_name}")
    if ident and ident != page_id:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "bookstack",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": url,
    }
