"""Woodpecker CI 适配器：/healthz 健康检查 + 流水线/仓库/Agent/Cron/部署/密钥/用户/登录 webhook 事件归一化。"""

import re

name = "woodpecker"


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
    if "login" in low or "auth" in low or "signin" in low:
        if any(w in low for w in ("fail", "invalid", "denied", "lock", "error")):
            return "login-failed", "high"
        return "login-success", "low"
    if "pipeline" in low or "build" in low:
        if any(w in low for w in ("kill", "fail", "error", "declined")):
            return "pipeline-failed", "high"
        if any(w in low for w in ("cancel",)):
            return "pipeline-canceled", "medium"
        if any(w in low for w in ("complete", "success", "finish", "pass")):
            return "pipeline-completed", "low"
        if any(w in low for w in ("start", "create", "queue", "running", "request", "approve", "trigger")):
            return "pipeline-started", "low"
        return "pipeline-event", "medium"
    if "agent" in low:
        if any(w in low for w in ("disconnect", "offline", "lost", "timeout")):
            return "agent-disconnected", "high"
        if any(w in low for w in ("connect", "register", "online", "ready")):
            return "agent-connected", "low"
        if any(w in low for w in ("fail", "error")):
            return "agent-error", "high"
        return "agent-event", "medium"
    if "cron" in low:
        if any(w in low for w in ("fail", "error")):
            return "cron-failed", "high"
        if any(w in low for w in ("trigger", "run", "start", "exec")):
            return "cron-triggered", "low"
        return "cron-event", "medium"
    if "deployment" in low or "deploy" in low:
        if any(w in low for w in ("fail", "error")):
            return "deployment-failed", "high"
        if any(w in low for w in ("complete", "success", "finish")):
            return "deployment-completed", "low"
        if any(w in low for w in ("create", "start", "queue", "request")):
            return "deployment-created", "low"
        return "deployment-event", "medium"
    if "repo" in low or "repository" in low:
        if any(w in low for w in ("delete", "remove")):
            return "repo-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "repo-created", "low"
        if any(w in low for w in ("update", "refresh", "enable", "disable", "repair", "rename")):
            return "repo-updated", "low"
        return "repo-event", "medium"
    if "secret" in low or "registry" in low:
        if any(w in low for w in ("delete", "remove")):
            return "secret-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "secret-created", "low"
        return "secret-updated", "low"
    if "user" in low or "account" in low:
        if any(w in low for w in ("delete", "remove", "block", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "fail" in low or "error" in low:
        return "error", "high"
    return (_slug(raw or f"{category}-{action}"), "medium")


def _dict(payload: dict, *keys):
    for key in keys:
        val = payload.get(key)
        if isinstance(val, dict):
            return val
    return {}


def parse_event(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {"source": "woodpecker", "event": "unknown", "severity": "medium",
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
    repo = _dict(payload, "repo", "repository") or _dict(data, "repo", "repository")
    pipeline = _dict(payload, "pipeline", "build") or _dict(data, "pipeline", "build")
    agent = _dict(payload, "agent") or _dict(data, "agent")
    cron = _dict(payload, "cron") or _dict(data, "cron")
    deployment = _dict(payload, "deployment") or _dict(data, "deployment")
    secret = _dict(payload, "secret", "registry") or _dict(data, "secret", "registry")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not data:
        data = payload

    repo_name = _text(repo.get("name") or repo.get("full_name") or repo.get("fullName") or payload.get("repo_name") or "", 120)
    repo_full = _text(repo.get("full_name") or repo.get("fullName") or payload.get("repo_full_name") or "", 160)
    pipe_num = pipeline.get("number") if pipeline.get("number") is not None else (pipeline.get("id") if pipeline.get("id") is not None else (payload.get("pipeline_number") if payload.get("pipeline_number") is not None else payload.get("number")))
    pipe_branch = _text(pipeline.get("branch") or payload.get("branch") or "", 100)
    pipe_commit = _text(pipeline.get("commit") or pipeline.get("sha") or payload.get("commit") or "", 60)
    pipe_status = _text(pipeline.get("status") or payload.get("status") or "", 40)
    agent_name = _text(agent.get("name") or agent.get("id") or payload.get("agent_name") or "", 100)
    agent_addr = _text(agent.get("address") or payload.get("address") or "", 100)
    cron_name = _text(cron.get("name") or payload.get("cron_name") or "", 100)
    dep_env = _text(deployment.get("task") or deployment.get("environment") or deployment.get("name") or payload.get("environment") or "", 100)
    secret_name = _text(secret.get("name") or payload.get("secret_name") or "", 100)
    actor_raw = payload.get("actor") or payload.get("username")
    if not actor_raw and isinstance(payload.get("user"), str):
        actor_raw = payload.get("user")
    if not actor_raw and isinstance(data.get("user"), str):
        actor_raw = data.get("user")
    actor = _text(actor_raw or data.get("username") or "", 80)
    if not actor and user_obj:
        actor = _text(user_obj.get("login") or user_obj.get("name") or user_obj.get("username") or user_obj.get("email") or "", 80)
    ident = _text(payload.get("id") or data.get("id") or "", 60)
    error_txt = _text(payload.get("error") or payload.get("message") or data.get("error") or "", 140)

    event, severity = _classify(category, action, raw)
    family, _, verb = event.partition("-")
    if family == "pipeline":
        base_label = repo_name or repo_full or "repo"
        title_label = f"{base_label} #{pipe_num}" if pipe_num not in (None, "") else base_label
    elif family == "repo":
        title_label = repo_name or repo_full or ident
    elif family == "agent":
        title_label = agent_name or ident
    elif family == "cron":
        title_label = cron_name or ident
    elif family == "deployment":
        title_label = dep_env or repo_name or ident
    elif family == "secret":
        title_label = secret_name or ident
    elif family == "user":
        title_label = actor or ident
    else:
        title_label = actor or repo_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family in ("pipeline", "repo", "agent", "cron", "deployment", "secret", "user"):
        title_out = f"Woodpecker {family} {verb}: {title_label}"
    elif event == "login-failed":
        title_out = f"Woodpecker login failed: {actor or 'unknown user'}"
    elif event == "login-success":
        title_out = f"Woodpecker login: {actor or 'unknown user'}"
    else:
        title_out = f"Woodpecker {verb}: {title_label}"

    if family in ("pipeline", "deployment"):
        project = repo_full or repo_name or title_label
    elif family == "repo":
        project = repo_name or repo_full or title_label
    elif family == "agent":
        project = agent_name or "Woodpecker agents"
    elif family == "cron":
        project = repo_full or repo_name or title_label
    elif family == "secret":
        project = repo_full or repo_name or title_label
    elif family == "user":
        project = title_label
    elif event in ("login-failed", "login-success"):
        project = actor or "Woodpecker auth"
    else:
        project = repo_full or repo_name or title_label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if repo_full:
        bits.append(f"repo={repo_full}")
    if pipe_branch:
        bits.append(f"branch={pipe_branch}")
    if pipe_commit:
        bits.append(f"commit={pipe_commit}")
    if pipe_status:
        bits.append(f"status={pipe_status}")
    if agent_addr:
        bits.append(f"address={agent_addr}")
    if dep_env:
        bits.append(f"env={dep_env}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "woodpecker",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
