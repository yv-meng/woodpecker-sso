# Woodpecker CI Pipeline Hub (woodpecker-sso)

TOS 7 Deb application (iframe / `.sock`): a TOS-authenticated gateway, access-audit portal and
webhook event bridge for Woodpecker.

## Integration points

- **TOS authentication**: platform `Cookie` + `X-Csrf-Token` headers required (HTTP 401 otherwise).
- **Upstream health probe**: `GET /api/healthz` probes the configured upstream Woodpecker
  `/healthz` endpoint (default `http://127.0.0.1:8000`).
- **Webhook bridge**: `POST /v2/proxy/woodpecker-sso/api/webhook` normalizes Woodpecker CI event payloads
  (`type`/`action` or `event` strings; `repo`/`pipeline`/`agent`/`cron`/`deployment`/`secret`/`user`/`data` blocks):
  - pipelines: `pipeline-started`/`pipeline-completed` (low), `pipeline-canceled`/`pipeline-event` (medium), `pipeline-failed` (high)
  - repositories: `repo-created`/`repo-updated` (low), `repo-deleted`/`repo-event` (medium)
  - agents: `agent-connected` (low), `agent-event` (medium), `agent-disconnected`/`agent-error` (high)
  - cron / deployments / secrets: `cron-triggered`, `deployment-created`/`deployment-completed`, `secret-created`/`secret-updated` (low); `cron-failed`/`deployment-failed` (high); `secret-deleted` (medium)
  - users / auth: `user-*`, `login-failed` (high), `login-success` (low), `error`
- **Audit**: `GET /api/audit` records access and normalized webhook events (JSONL, 2 MB rotation).

## Build / test

```bash
python3 gateway-kit/generate.py --app=woodpecker-sso --name="Woodpecker CI Pipeline Hub" \
  --adapter=woodpecker --upstream=http://127.0.0.1:8000 \
  --repo=https://github.com/yv-meng/woodpecker-sso --version=1.0.0
python3 test_deb_local.py woodpecker-sso <work_dir>
```

## Runtime permissions

| Permission / path | Purpose |
|---|---|
| Unix socket `/var/api/woodpecker-sso.sock` | TOS platform proxy |
| `/usr/local/woodpecker-sso/data`, `logs` | config + audit logs |
| system user/group `woodpecker-sso` (created by postinst) | isolated runtime |
| Shared Folder: None | no shared folders used |
