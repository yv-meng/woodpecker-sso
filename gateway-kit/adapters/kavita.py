"""Kavita 适配器：/api/health 健康检查 + 书库/漫画/扫描/用户/登录/阅读列表 webhook 事件归一化。"""

import re

name = "kavita"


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
    if "scan" in low:
        if any(w in low for w in ("fail", "error")):
            return "scan-failed", "high"
        if any(w in low for w in ("complete", "done", "finish")):
            return "scan-completed", "low"
        if any(w in low for w in ("start", "begin", "run")):
            return "scan-started", "low"
        return "scan-event", "medium"
    if "library" in low or "library" in cat:
        if any(w in low for w in ("fail", "error")):
            return "library-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "library-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "library-created", "low"
        if any(w in low for w in ("update", "edit", "change")):
            return "library-updated", "low"
        return "library-event", "medium"
    if "series" in low:
        if any(w in low for w in ("fail", "error")):
            return "series-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "series-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "series-created", "low"
        if any(w in low for w in ("update", "edit", "change", "meta")):
            return "series-updated", "low"
        return "series-event", "medium"
    if "chapter" in low or "volume" in low:
        if any(w in low for w in ("fail", "error")):
            return "chapter-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "chapter-deleted", "medium"
        if any(w in low for w in ("read", "progress", "finished", "complete")):
            return "chapter-read", "low"
        return "chapter-updated", "low"
    if "reading" in low or "bookmark" in low:
        if any(w in low for w in ("delete", "remove")):
            return "reading-list-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "reading-list-created", "low"
        return "reading-list-updated", "low"
    if "collection" in low:
        if any(w in low for w in ("delete", "remove")):
            return "collection-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "collection-created", "low"
        return "collection-updated", "low"
    if "backup" in low:
        if any(w in low for w in ("fail", "error")):
            return "backup-failed", "high"
        if any(w in low for w in ("delete", "remove")):
            return "backup-deleted", "medium"
        return "backup-created", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "register")):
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
        return {"source": "kavita", "event": "unknown", "severity": "medium",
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
    library = _dict(payload, "library") or _dict(data, "library")
    series = _dict(payload, "series") or _dict(data, "series")
    chapter = _dict(payload, "chapter", "volume") or _dict(data, "chapter", "volume")
    reading = _dict(payload, "readingList", "reading_list", "readinglist") or _dict(data, "readingList", "reading_list", "readinglist")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not library and category.lower().startswith("library"):
        library = data or payload
    if not series and category.lower().startswith("series"):
        series = data or payload
    if not data:
        data = payload

    lib_name = _text(library.get("name") or payload.get("library_name") or data.get("library_name") or "", 120)
    series_name = _text(series.get("name") or series.get("title") or payload.get("series_name") or data.get("series_name") or "", 140)
    series_id = _text(series.get("id") or payload.get("series_id") or "", 60)
    chapter_name = _text(chapter.get("title") or chapter.get("name") or payload.get("chapter_title") or data.get("chapter_title") or "", 140)
    chapter_num = chapter.get("number") if "number" in chapter else (chapter.get("volumeNumber") if "volumeNumber" in chapter else payload.get("chapter_number"))
    reading_name = _text(reading.get("name") or reading.get("title") or payload.get("reading_list_name") or "", 120)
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
    if family == "library":
        title_label = lib_name or ident
    elif family == "series":
        title_label = series_name or series_id or ident
    elif family == "chapter":
        title_label = _text(" ".join(x for x in (series_name, chapter_name, f"#{chapter_num}" if chapter_num is not None else "") if x), 120) or ident
    elif family == "reading-list":
        title_label = reading_name or ident
    elif family in ("collection", "backup"):
        title_label = _text(payload.get("name") or reading_name or ident or "", 100) or family
    else:
        title_label = actor or lib_name or series_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "library":
        title_out = f"Kavita library {verb}: {title_label}"
        project = title_label
    elif family == "series":
        title_out = f"Kavita series {verb}: {title_label}"
        project = lib_name or title_label
    elif family == "chapter":
        title_out = f"Kavita chapter {verb}: {title_label}"
        project = series_name or title_label
    elif family == "scan":
        title_out = f"Kavita scan {verb}: {lib_name or title_label}"
        project = lib_name or title_label
    elif family == "reading-list":
        title_out = f"Kavita reading list {verb}: {title_label}"
        project = title_label
    elif event == "login-failed":
        title_out = f"Kavita login failed: {actor or 'unknown user'}"
        project = actor or "Kavita auth"
    elif event == "login-success":
        title_out = f"Kavita login: {actor or 'unknown user'}"
        project = actor or "Kavita auth"
    elif family == "user":
        title_out = f"Kavita user {verb}: {actor or title_label}"
        project = actor or title_label
    else:
        title_out = f"Kavita {verb}: {title_label}"
        project = lib_name or series_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if lib_name:
        bits.append(f"library={lib_name}")
    if series_id:
        bits.append(f"series={series_id}")
    if series_name:
        bits.append(f"seriesName={series_name}")
    if chapter_name:
        bits.append(f"chapter={chapter_name}")
    if chapter_num is not None:
        bits.append(f"number={chapter_num}")
    if reading_name and reading_name != title_label:
        bits.append(f"readingList={reading_name}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "kavita",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
