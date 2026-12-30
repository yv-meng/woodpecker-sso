"""Navidrome 适配器：/ping 健康检查 + 媒体/扫描/播放列表/收藏/用户/登录 webhook 事件归一化。"""

import re

name = "navidrome"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/ping" if base else ""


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
    if "playlist" in low:
        if any(w in low for w in ("delete", "remove")):
            return "playlist-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "playlist-created", "low"
        return "playlist-updated", "low"
    if "play" in low:
        if any(w in low for w in ("fail", "error")):
            return "play-error", "high"
        return "track-played", "low"
    if "favorite" in low or "star" in low:
        if any(w in low for w in ("remove", "unstar", "unfavorite", "delete")):
            return "favorite-removed", "low"
        return "favorite-added", "low"
    if "share" in low:
        if any(w in low for w in ("delete", "remove")):
            return "share-deleted", "medium"
        return "share-created", "low"
    if "user" in low or "account" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "song" in low or "track" in low or "album" in low or "artist" in low or "media" in low or "library" in low:
        if any(w in low for w in ("fail", "error")):
            return "media-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "media-deleted", "medium"
        if any(w in low for w in ("create", "add", "new", "import")):
            return "media-added", "low"
        return "media-updated", "low"
    if "radio" in low:
        return "radio-updated", "low"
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
        return {"source": "navidrome", "event": "unknown", "severity": "medium",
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
    media = _dict(payload, "media", "song", "track", "album", "artist") or _dict(data, "media", "song", "track", "album", "artist")
    playlist = _dict(payload, "playlist") or _dict(data, "playlist")
    scan = _dict(payload, "scan") or _dict(data, "scan")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not data:
        data = payload

    media_name = _text(media.get("title") or media.get("name") or payload.get("title") or payload.get("track") or "", 140)
    media_artist = _text(media.get("artist") or media.get("albumArtist") or payload.get("artist") or "", 100)
    media_album = _text(media.get("album") or payload.get("album") or "", 100)
    playlist_name = _text(playlist.get("name") or payload.get("playlist_name") or "", 120)
    scan_count = scan.get("count") if "count" in scan else (scan.get("total") if "total" in scan else payload.get("count"))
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
    if family == "media":
        title_label = media_name or ident
    elif family == "playlist":
        title_label = playlist_name or ident
    elif family == "scan":
        title_label = media_name or _text(payload.get("library") or "", 80) or ident or "library"
    elif family == "track":
        title_label = media_name or ident
    elif family == "favorite":
        title_label = media_name or ident or actor
    else:
        title_label = actor or media_name or playlist_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "media":
        title_out = f"Navidrome media {verb}: {title_label}"
        project = media_artist or title_label
    elif family == "playlist":
        title_out = f"Navidrome playlist {verb}: {title_label}"
        project = title_label
    elif family == "scan":
        title_out = f"Navidrome scan {verb}: {title_label}"
        project = title_label
    elif event == "track-played":
        title_out = f"Navidrome track played: {title_label}"
        project = media_artist or title_label
    elif family == "favorite":
        title_out = f"Navidrome favorite {verb}: {title_label}"
        project = media_artist or title_label
    elif family == "share":
        title_out = f"Navidrome share {verb}: {title_label}"
        project = title_label
    elif event == "login-failed":
        title_out = f"Navidrome login failed: {actor or 'unknown user'}"
        project = actor or "Navidrome auth"
    elif event == "login-success":
        title_out = f"Navidrome login: {actor or 'unknown user'}"
        project = actor or "Navidrome auth"
    elif family == "user":
        title_out = f"Navidrome user {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"Navidrome {verb}: {title_label}"
        project = title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if media_artist:
        bits.append(f"artist={media_artist}")
    if media_album:
        bits.append(f"album={media_album}")
    if playlist_name and playlist_name != title_label:
        bits.append(f"playlist={playlist_name}")
    if scan_count is not None:
        bits.append(f"count={scan_count}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "navidrome",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
