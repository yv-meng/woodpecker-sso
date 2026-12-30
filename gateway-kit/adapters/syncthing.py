"""Syncthing 适配器：/rest/noauth/health 健康检查 + 设备/文件夹/文件/分享/登录 webhook 事件归一化。"""

import re

name = "syncthing"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/rest/noauth/health" if base else ""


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
    if "device" in low or "peer" in low:
        if any(w in low for w in ("fail", "error")):
            return "device-error", "high"
        if any(w in low for w in ("disconnect", "offline", "lost", "down")):
            return "device-disconnected", "medium"
        if any(w in low for w in ("connect", "online", "up", "online")):
            return "device-connected", "low"
        if any(w in low for w in ("pause", "suspend")):
            return "device-paused", "medium"
        if any(w in low for w in ("resume", "unpause")):
            return "device-resumed", "low"
        if any(w in low for w in ("delete", "remove")):
            return "device-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "device-created", "low"
        return "device-updated", "low"
    if "folder" in low or "share" in low:
        if "share" in low and not "folder" in cat:
            if any(w in low for w in ("reject", "decline", "deny")):
                return "share-rejected", "medium"
            if any(w in low for w in ("accept", "approve")):
                return "share-accepted", "low"
            if any(w in low for w in ("offer", "invite", "request")):
                return "share-offered", "low"
            return "share-event", "medium"
        if any(w in low for w in ("fail", "error")):
            return "folder-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "folder-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "folder-created", "low"
        if any(w in low for w in ("pause",)):
            return "folder-paused", "medium"
        return "folder-updated", "low"
    if "file" in low or "item" in low:
        if any(w in low for w in ("conflict", "clash")):
            return "file-conflict", "medium"
        if any(w in low for w in ("fail", "error")):
            return "file-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "file-deleted", "low"
        if any(w in low for w in ("sync", "download", "complete", "finish")):
            return "file-synced", "low"
        return "file-event", "low"
    if "backup" in low:
        if any(w in low for w in ("fail", "error")):
            return "backup-failed", "high"
        return "backup-created", "low"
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
        return {"source": "syncthing", "event": "unknown", "severity": "medium",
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
    device = _dict(payload, "device", "peer") or _dict(data, "device", "peer")
    folder = _dict(payload, "folder") or _dict(data, "folder")
    file_obj = _dict(payload, "file", "item") or _dict(data, "file", "item")
    share = _dict(payload, "share") or _dict(data, "share")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not device and category.lower().startswith(("device", "peer")):
        device = data or payload
    if not folder and category.lower().startswith("folder"):
        folder = data or payload
    if not data:
        data = payload

    dev_name = _text(device.get("name") or device.get("deviceID") or device.get("id") or payload.get("device_name") or "", 120)
    dev_id = _text(device.get("deviceID") or device.get("id") or payload.get("device_id") or "", 80)
    folder_name = _text(folder.get("label") or folder.get("id") or payload.get("folder_label") or "", 120)
    folder_id = _text(folder.get("id") or payload.get("folder_id") or "", 80)
    file_name = _text(file_obj.get("name") or file_obj.get("path") or payload.get("file_name") or "", 160)
    share_name = _text(share.get("folder") or share.get("folderLabel") or share.get("name") or payload.get("share_name") or "", 120)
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
    if family == "device":
        title_label = dev_name or dev_id or ident
    elif family == "folder":
        title_label = folder_name or folder_id or ident
    elif family == "file":
        title_label = file_name or ident
    elif family == "share":
        title_label = share_name or ident
    else:
        title_label = actor or dev_name or folder_name or file_name or share_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "device":
        title_out = f"Syncthing device {verb}: {title_label}"
        project = folder_name or title_label
    elif family == "folder":
        title_out = f"Syncthing folder {verb}: {title_label}"
        project = title_label
    elif family == "file":
        title_out = f"Syncthing file {verb}: {title_label}"
        project = folder_name or title_label
    elif family == "share":
        title_out = f"Syncthing share {verb}: {title_label}"
        project = title_label
    elif event == "login-failed":
        title_out = f"Syncthing login failed: {actor or 'unknown user'}"
        project = actor or "Syncthing auth"
    elif event == "login-success":
        title_out = f"Syncthing login: {actor or 'unknown user'}"
        project = actor or "Syncthing auth"
    elif family == "user":
        title_out = f"Syncthing user {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"Syncthing {verb}: {title_label}"
        project = folder_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if dev_id:
        bits.append(f"device={dev_id}")
    if folder_id:
        bits.append(f"folder={folder_id}")
    if file_name:
        bits.append(f"file={file_name}")
    if share_name:
        bits.append(f"share={share_name}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "syncthing",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
