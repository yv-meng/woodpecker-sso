"""Semaphore 适配器：/api/ping 健康检查 + 任务/模板/项目/清单/环境/用户/登录 webhook 事件归一化。"""

import re

name = "semaphore"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/api/ping" if base else ""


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
    if "task" in low:
        if any(w in low for w in ("fail", "error")):
            return "task-failed", "high"
        if any(w in low for w in ("stop", "cancel", "abort")):
            return "task-stopped", "medium"
        if any(w in low for w in ("complete", "success", "done", "finish")):
            return "task-completed", "low"
        if any(w in low for w in ("start", "begin", "run")):
            return "task-started", "low"
        if any(w in low for w in ("delete", "remove")):
            return "task-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "task-created", "low"
        return "task-event", "medium"
    if "template" in low:
        if any(w in low for w in ("fail", "error")):
            return "template-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "template-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "template-created", "low"
        return "template-updated", "low"
    if "project" in low:
        if any(w in low for w in ("delete", "remove")):
            return "project-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "project-created", "low"
        return "project-updated", "low"
    if "inventory" in low:
        if any(w in low for w in ("delete", "remove")):
            return "inventory-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "inventory-created", "low"
        return "inventory-updated", "low"
    if "environment" in low or "repository" in low or "schedule" in low or "key" in low:
        if any(w in low for w in ("delete", "remove")):
            return "config-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "config-created", "low"
        return "config-updated", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "runner" in low:
        if any(w in low for w in ("fail", "error", "offline", "lost")):
            return "runner-failed", "high"
        if any(w in low for w in ("online", "ready", "connect")):
            return "runner-online", "low"
        return "runner-event", "medium"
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
        return {"source": "semaphore", "event": "unknown", "severity": "medium",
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
    task = _dict(payload, "task") or _dict(data, "task")
    template = _dict(payload, "template") or _dict(data, "template")
    project = _dict(payload, "project") or _dict(data, "project")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not task and category.lower().startswith("task"):
        task = data or payload
    if not template and category.lower().startswith("template"):
        template = data or payload
    if not project and category.lower().startswith("project"):
        project = data or payload
    if not data:
        data = payload

    task_name = _text(task.get("name") or task.get("title") or payload.get("task_name") or "", 140)
    task_id = _text(task.get("id") or payload.get("task_id") or "", 60)
    task_status = _text(task.get("status") or payload.get("status") or "", 40)
    template_name = _text(template.get("name") or template.get("title") or payload.get("template_name") or "", 140)
    template_id = _text(template.get("id") or payload.get("template_id") or "", 60)
    project_name = _text(project.get("name") or payload.get("project_name") or "", 120)
    project_id = _text(project.get("id") or payload.get("project_id") or "", 60)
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
    if family == "task":
        title_label = task_name or template_name or task_id or ident
    elif family == "template":
        title_label = template_name or template_id or ident
    elif family == "project":
        title_label = project_name or project_id or ident
    else:
        title_label = actor or project_name or task_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family == "task":
        title_out = f"Semaphore task {verb}: {title_label}"
        project_out = project_name or template_name or title_label
    elif family == "template":
        title_out = f"Semaphore template {verb}: {title_label}"
        project_out = project_name or title_label
    elif family == "project":
        title_out = f"Semaphore project {verb}: {title_label}"
        project_out = title_label
    elif event == "login-failed":
        title_out = f"Semaphore login failed: {actor or 'unknown user'}"
        project_out = actor or "Semaphore auth"
    elif event == "login-success":
        title_out = f"Semaphore login: {actor or 'unknown user'}"
        project_out = actor or "Semaphore auth"
    elif family == "user":
        title_out = f"Semaphore user {verb}: {title_label}"
        project_out = title_label
    elif family == "runner":
        title_out = f"Semaphore runner {verb}: {title_label}"
        project_out = title_label
    else:
        title_out = f"Semaphore {verb}: {title_label}"
        project_out = project_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if project_id:
        bits.append(f"project={project_id}")
    if template_id:
        bits.append(f"template={template_id}")
    if task_id:
        bits.append(f"task={task_id}")
    if task_status:
        bits.append(f"status={task_status}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "semaphore",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project_out, 120),
        "actor": actor,
        "url": "",
    }
