"""DocuSeal 适配器：/up 健康检查 + 提交/签署人/模板/用户/登录 webhook 事件归一化。"""

import re

name = "docuseal"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/up" if base else ""


def _text(value, limit: int = 240) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return s or "event"


def _classify(category: str, action: str, raw: str) -> tuple[str, str]:
    low = f"{category} {action} {raw}".lower()
    cat = (category or "").lower().strip()
    act = (action or "").lower().strip()
    if "login" in low or "signin" in low or "auth" in low:
        if any(w in low for w in ("fail", "invalid", "denied", "lock", "error")):
            return "login-failed", "high"
        return "login-success", "low"
    if "template" in low:
        if any(w in low for w in ("fail", "error")):
            return "template-error", "high"
        if any(w in low for w in ("delete", "remove", "archive")):
            return "template-archived", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "template-created", "low"
        if any(w in low for w in ("update", "edit", "change")):
            return "template-updated", "low"
        return "template-event", "medium"
    if "submitter" in low or "signer" in low:
        if any(w in low for w in ("fail", "error")):
            return "submitter-error", "high"
        if any(w in low for w in ("decline", "reject", "refuse")):
            return "submitter-declined", "high"
        if any(w in low for w in ("complete", "signed", "finish")):
            return "submitter-completed", "low"
        if any(w in low for w in ("open", "view")):
            return "submitter-opened", "low"
        if any(w in low for w in ("sent", "send")):
            return "submitter-sent", "low"
        if any(w in low for w in ("archive", "delete", "remove")):
            return "submitter-archived", "medium"
        if any(w in low for w in ("update", "edit", "change")):
            return "submitter-updated", "low"
        if any(w in low for w in ("create", "add", "new")):
            return "submitter-created", "low"
        return "submitter-event", "medium"
    if "submission" in low or "document" in low:
        if any(w in low for w in ("fail", "error")):
            return "submission-error", "high"
        if any(w in low for w in ("decline", "reject")):
            return "submission-declined", "high"
        if any(w in low for w in ("complete", "signed", "finish")):
            return "submission-completed", "low"
        if any(w in low for w in ("expire", "overdue")):
            return "submission-expired", "medium"
        if any(w in low for w in ("archive", "delete", "remove")):
            return "submission-archived", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "submission-created", "low"
        if any(w in low for w in ("update", "edit", "change")):
            return "submission-updated", "low"
        return "submission-event", "medium"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "team" in low or "group" in low:
        if any(w in low for w in ("delete", "remove")):
            return "team-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "team-created", "medium"
        return "team-updated", "low"
    if "webhook" in low or "api" in low:
        if any(w in low for w in ("delete", "remove", "revoke")):
            return "api-key-deleted", "medium"
        return "api-key-updated", "medium"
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
        return {"source": "docuseal", "event": "unknown", "severity": "medium",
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
    submission = _dict(payload, "submission", "document") or _dict(data, "submission", "document")
    submitter = _dict(payload, "submitter", "signer") or _dict(data, "submitter", "signer")
    template = _dict(payload, "template") or _dict(data, "template")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not template and category.lower().startswith("template"):
        template = data or payload
    if not submission and category.lower().startswith(("submission", "document")):
        submission = data or payload
    if not submitter and category.lower().startswith(("submitter", "signer")):
        submitter = data or payload
    if not data:
        data = payload

    sub_name = _text(submission.get("name") or submission.get("title") or payload.get("submission_name") or "", 140)
    sub_id = _text(submission.get("id") or payload.get("submission_id") or "", 60)
    sub_status = _text(submission.get("status") or payload.get("status") or "", 40)
    template_name = _text(template.get("name") or template.get("title") or payload.get("template_name") or "", 140)
    template_id = _text(template.get("id") or payload.get("template_id") or "", 60)
    signer_name = _text(submitter.get("name") or submitter.get("email") or submitter.get("friendly_name") or "", 120)
    signer_email = _text(submitter.get("email") or "", 120)
    signer_id = _text(submitter.get("id") or payload.get("submitter_id") or "", 60)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor and user_obj:
        actor = _text(user_obj.get("name") or user_obj.get("email") or user_obj.get("username") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or "", 60)
    sub_url = _text(submission.get("url") or payload.get("url") or payload.get("slug") or "", 200)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or "", 140)
    timestamp = _text(payload.get("timestamp") or payload.get("created_at") or "", 40)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "submission":
        title_label = sub_name or sub_id or "document"
    elif family == "submitter":
        title_label = signer_name or signer_id or "signer"
    elif family == "template":
        title_label = template_name or template_id or "template"
    elif family in ("user", "team"):
        title_label = actor or ident or "user"
    else:
        title_label = actor or sub_name or template_name or signer_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "submission":
        title_out = f"DocuSeal submission {verb}: {title_label}"
        project = sub_name or template_name or title_label
    elif family == "submitter":
        title_out = f"DocuSeal submitter {verb}: {title_label}"
        project = sub_name or template_name or title_label
    elif family == "template":
        title_out = f"DocuSeal template {verb}: {title_label}"
        project = template_name or title_label
    elif event == "login-failed":
        title_out = f"DocuSeal login failed: {actor or 'unknown user'}"
        project = actor or "DocuSeal auth"
    elif event == "login-success":
        title_out = f"DocuSeal login: {actor or 'unknown user'}"
        project = actor or "DocuSeal auth"
    elif family in ("user", "team", "api-key"):
        title_out = f"DocuSeal {family} {verb}: {title_label}"
        project = title_label
    else:
        title_out = f"DocuSeal {verb}: {title_label}"
        project = sub_name or template_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if sub_id:
        bits.append(f"submission={sub_id}")
    if sub_status:
        bits.append(f"status={sub_status}")
    if template_id:
        bits.append(f"template={template_id}")
    if signer_email:
        bits.append(f"submitter={signer_email}")
    if signer_id and not signer_email:
        bits.append(f"submitter={signer_id}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if timestamp:
        bits.append(f"at={timestamp}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "docuseal",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": sub_url,
    }
