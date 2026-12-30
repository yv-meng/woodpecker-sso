"""Superset 适配器：/health 健康检查 + 仪表盘/图表/数据集/数据库/告警/报表/用户/登录 webhook 事件归一化。"""

import re

name = "superset"


def health_url(upstream: str) -> str:
    base = str(upstream or "").rstrip("/")
    return f"{base}/health" if base else ""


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
    if "alert" in low:
        if any(w in low for w in ("fail", "error")):
            return "alert-failed", "high"
        if any(w in low for w in ("trigger", "fired", "fire")):
            return "alert-triggered", "medium"
        if any(w in low for w in ("delete", "remove")):
            return "alert-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "alert-created", "low"
        return "alert-updated", "low"
    if "report" in low or "schedule" in low:
        if any(w in low for w in ("fail", "error")):
            return "report-failed", "high"
        if any(w in low for w in ("send", "sent", "deliver", "email")):
            return "report-sent", "low"
        if any(w in low for w in ("delete", "remove")):
            return "report-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "report-created", "low"
        return "report-updated", "low"
    if "dashboard" in low:
        if any(w in low for w in ("fail", "error")):
            return "dashboard-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "dashboard-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "dashboard-created", "low"
        return "dashboard-updated", "low"
    if "chart" in low or "slice" in low:
        if any(w in low for w in ("fail", "error")):
            return "chart-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "chart-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "chart-created", "low"
        return "chart-updated", "low"
    if "dataset" in low or "datasource" in low:
        if any(w in low for w in ("fail", "error")):
            return "dataset-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "dataset-deleted", "medium"
        if any(w in low for w in ("create", "add", "new")):
            return "dataset-created", "low"
        return "dataset-updated", "low"
    if "database" in low or "connection" in low:
        if any(w in low for w in ("fail", "error")):
            return "database-error", "high"
        if any(w in low for w in ("delete", "remove")):
            return "database-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "database-created", "low"
        return "database-updated", "low"
    if "user" in low or "account" in low or "member" in low:
        if any(w in low for w in ("delete", "remove", "disable")):
            return "user-deleted", "high"
        if any(w in low for w in ("create", "add", "new")):
            return "user-created", "medium"
        return "user-updated", "medium"
    if "role" in low or "permission" in low:
        if any(w in low for w in ("delete", "remove", "revoke")):
            return "role-deleted", "medium"
        return "role-updated", "medium"
    if "query" in low or "sql" in low:
        if any(w in low for w in ("fail", "error", "denied", "blocked")):
            return "query-failed", "high"
        return "query-executed", "low"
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
        return {"source": "superset", "event": "unknown", "severity": "medium",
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
    dashboard = _dict(payload, "dashboard") or _dict(data, "dashboard")
    chart = _dict(payload, "chart", "slice") or _dict(data, "chart", "slice")
    dataset = _dict(payload, "dataset", "datasource") or _dict(data, "dataset", "datasource")
    database = _dict(payload, "database") or _dict(data, "database")
    alert = _dict(payload, "alert") or _dict(data, "alert")
    report = _dict(payload, "report") or _dict(data, "report")
    user_obj = payload.get("user") if isinstance(payload.get("user"), dict) else (data.get("user") if isinstance(data.get("user"), dict) else {})
    if not dashboard and category.lower().startswith("dashboard"):
        dashboard = data or payload
    if not chart and category.lower().startswith(("chart", "slice")):
        chart = data or payload
    if not data:
        data = payload

    dash_name = _text(dashboard.get("title") or dashboard.get("dashboard_title") or dashboard.get("name") or payload.get("dashboard_title") or "", 140)
    dash_id = _text(dashboard.get("id") or payload.get("dashboard_id") or "", 60)
    chart_name = _text(chart.get("slice_name") or chart.get("name") or chart.get("title") or payload.get("slice_name") or "", 140)
    chart_id = _text(chart.get("id") or payload.get("chart_id") or payload.get("slice_id") or "", 60)
    dataset_name = _text(dataset.get("name") or dataset.get("table_name") or payload.get("dataset_name") or "", 140)
    dataset_id = _text(dataset.get("id") or payload.get("dataset_id") or "", 60)
    db_name = _text(database.get("database_name") or database.get("name") or payload.get("database_name") or "", 120)
    db_id = _text(database.get("id") or payload.get("database_id") or "", 60)
    alert_name = _text(alert.get("name") or alert.get("label") or payload.get("alert_name") or "", 140)
    report_name = _text(report.get("name") or report.get("label") or payload.get("report_name") or "", 140)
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
    if family == "dashboard":
        label = dash_name or dash_id or ident
    elif family == "chart":
        label = chart_name or chart_id or ident
    elif family == "dataset":
        label = dataset_name or dataset_id or ident
    elif family == "database":
        label = db_name or db_id or ident
    elif family == "alert":
        label = alert_name or ident
    elif family == "report":
        label = report_name or ident
    else:
        label = actor or dash_name or chart_name or dataset_name or db_name or alert_name or report_name or ident or _text(payload.get("name") or "", 80) or "item"

    if family in ("dashboard", "chart", "dataset", "database", "alert", "report"):
        title_out = f"Superset {family} {verb}: {label}"
        project = dash_name or label
    elif event == "login-failed":
        title_out = f"Superset login failed: {actor or 'unknown user'}"
        project = actor or "Superset auth"
    elif event == "login-success":
        title_out = f"Superset login: {actor or 'unknown user'}"
        project = actor or "Superset auth"
    elif family in ("user", "role"):
        title_out = f"Superset {family} {verb}: {label}"
        project = label
    elif family == "query":
        title_out = f"Superset query {verb}: {label}"
        project = db_name or label
    else:
        title_out = f"Superset {verb}: {label}"
        project = label

    bits = []
    if raw:
        bits.append(f"event={raw}")
    if dash_id:
        bits.append(f"dashboard={dash_id}")
    if chart_id:
        bits.append(f"chart={chart_id}")
    if dataset_id:
        bits.append(f"dataset={dataset_id}")
    if db_id:
        bits.append(f"database={db_id}")
    if ident:
        bits.append(f"id={ident}")
    if actor:
        bits.append(f"user={actor}")
    if error_txt:
        bits.append(f"error={error_txt}")
    body = _text(" | ".join(bits), 220)

    return {
        "source": "superset",
        "event": event,
        "severity": severity,
        "title": title_out[:160],
        "body": body,
        "project": _text(project, 120),
        "actor": actor,
        "url": "",
    }
