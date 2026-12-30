"""适配器注册表：每个应用一个适配器，负责健康检查 URL 与 webhook 事件解析。"""

from . import beszel, bookstack, changedetection, docuseal, donetick, gitea, grist, homarr, homebox, homepage, immich, karakeep, kavita, librechat, linkwarden, mealie, memos, miniflux, n8n, navidrome, nextcloud, notify, novu, outline, paperless, pocket_id, pocketbase, searxng, semaphore, shlink, superset, syncthing, tooljet, uptime_kuma, vaultwarden, wallabag, watchyourlan, wekan, woodpecker

ADAPTERS = {
    "beszel": beszel,
    "bookstack": bookstack,
    "changedetection": changedetection,
    "docuseal": docuseal,
    "donetick": donetick,
    "gitea": gitea,
    "grist": grist,
    "homarr": homarr,
    "homebox": homebox,
    "homepage": homepage,
    "immich": immich,
    "karakeep": karakeep,
    "kavita": kavita,
    "librechat": librechat,
    "linkwarden": linkwarden,
    "mealie": mealie,
    "memos": memos,
    "miniflux": miniflux,
    "n8n": n8n,
    "navidrome": navidrome,
    "nextcloud": nextcloud,
    "paperless": paperless,
    "searxng": searxng,
    "semaphore": semaphore,
    "shlink": shlink,
    "superset": superset,
    "syncthing": syncthing,
    "tooljet": tooljet,
    "wallabag": wallabag,
    "watchyourlan": watchyourlan,
    "notify": notify,
    "novu": novu,
    "outline": outline,
    "pocket-id": pocket_id,
    "pocketbase": pocketbase,
    "uptime-kuma": uptime_kuma,
    "vaultwarden": vaultwarden,
    "wekan": wekan,
    "woodpecker": woodpecker,
}

DEFAULT_ADAPTER = wekan


def load_adapter(name: str):
    return ADAPTERS.get(str(name or "").strip().lower(), DEFAULT_ADAPTER)
