"""Novu 适配器：/v1/health-check 健康检查 + 通知/工作流/订阅者/集成/主题/环境/用户/登录 webhook 事件归一化。"""

import re

name = "novu"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/v1/health-check" if base else ""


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
    if "notification" in low or "message" in low:
        if any(w in low for w in ("fail", "error", "bounce", "reject")):
            return "notification-failed", "high"
        if any(w in low for w in ("read", "seen", "open", "click")):
            return "notification-read", "low"
        if any(w in low for w in ("deliver", "sent", "send", "trigger", "queued")):
            return "notification-sent", "low"
        if any(w in low for w in ("delete", "remove")):
            return "notification-deleted", "medium"
        return "notification-event", "medium"
    if "workflow" in low or "pipeline" in low:
        if any(w in low for w in ("fail", "error")):
            return "workflow-failed", "high"
        if any(w in low for w in ("delete", "remove", "disable", "deactivate")):
            return "workflow-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "workflow-created", "low"
        if any(w in low for w in ("update", "edit", "change", "activate", "publish")):
            return "workflow-updated", "low"
        return "workflow-event", "medium"
    if "subscriber" in low or "subscrib" in low:
        if any(w in low for w in ("fail", "error")):
            return "subscriber-error", "high"
        if any(w in low for w in ("delete", "remove", "unsubscribe")):
            return "subscriber-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "subscribe", "sign")):
            return "subscriber-created", "medium"
        return "subscriber-updated", "medium"
    if "integration" in low or "provider" in low:
        if any(w in low for w in ("fail", "error")):
            return "integration-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "integration-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "integration-created", "low"
        return "integration-updated", "low"
    if "topic" in low:
        if any(w in low for w in ("delete", "remove")):
            return "topic-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "topic-created", "low"
        return "topic-updated", "low"
    if "layout" in low or "environment" in low or "apikey" in low or "api_key" in low or "api key" in low:
        if any(w in low for w in ("delete", "remove")):
            return "config-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "config-created", "low"
        return "config-updated", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new", "invite")):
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
        return {"source": "novu", "event": "unknown", "severity": "medium",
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
    notification = _dict(payload, "notification", "message") or _dict(data, "notification", "message")
    workflow = _dict(payload, "workflow", "template") or _dict(data, "workflow", "template")
    subscriber = _dict(payload, "subscriber") or _dict(data, "subscriber")
    integration = _dict(payload, "integration", "provider") or _dict(data, "integration", "provider")
    topic = _dict(payload, "topic") or _dict(data, "topic")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not data:
        data = payload

    notif_id = _text(notification.get("id") or notification.get("_id") or payload.get("notification_id") or "", 60)
    notif_title = _text(notification.get("title") or notification.get("subject") or notification.get("body") or "", 120)
    wf_name = _text(workflow.get("name") or workflow.get("triggerIdentifier") or workflow.get("id") or payload.get("workflow_name") or "", 140)
    wf_id = _text(workflow.get("id") or workflow.get("_id") or payload.get("workflow_id") or "", 60)
    sub_id = _text(subscriber.get("subscriberId") or subscriber.get("id") or subscriber.get("email") or payload.get("subscriber_id") or "", 80)
    sub_email = _text(subscriber.get("email") or "", 120)
    integ_name = _text(integration.get("name") or integration.get("providerId") or integration.get("identifier") or payload.get("integration_name") or "", 100)
    topic_name = _text(topic.get("name") or topic.get("key") or payload.get("topic_name") or "", 100)
    channel = _text((notification.get("channel") if isinstance(notification.get("channel"), str) else "") or payload.get("channel") or "", 40)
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
    if family == "notification":
        title_label = notif_title or notif_id or ident
    elif family == "workflow":
        title_label = wf_name or wf_id or ident
    elif family == "subscriber":
        title_label = sub_email or sub_id or ident
    elif family == "integration":
        title_label = integ_name or ident
    elif family == "topic":
        title_label = topic_name or ident
    else:
        title_label = actor or notif_title or wf_name or sub_email or integ_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "notification":
        title_out = f"Novu notification {verb}: {title_label}"
        project = wf_name or title_label
    elif family == "workflow":
        title_out = f"Novu workflow {verb}: {title_label}"
        project = title_label
    elif family == "subscriber":
        title_out = f"Novu subscriber {verb}: {title_label}"
        project = topic_name or title_label
    elif family == "integration":
        title_out = f"Novu integration {verb}: {title_label}"
        project = title_label
    elif family == "topic":
        title_out = f"Novu topic {verb}: {title_label}"
        project = title_label
    elif event == "login-failed":
        title_out = f"Novu login failed: {actor or 'unknown user'}"
        project = actor or "Novu auth"
    elif event == "login-success":
        title_out = f"Novu login: {actor or 'unknown user'}"
        project = actor or "Novu auth"
    elif family == "user":
        title_out = f"Novu user {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"Novu {verb}: {title_label}"
        project = wf_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if notif_id:
        bits.append(f"notification={notif_id}")
    if wf_id:
        bits.append(f"workflow={wf_id}")
    if sub_id:
        bits.append(f"subscriber={sub_id}")
    if channel:
        bits.append(f"channel={channel}")
    if topic_name:
        bits.append(f"topic={topic_name}")
    if integ_name:
        bits.append(f"integration={integ_name}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "novu",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
