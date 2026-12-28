"""Гостевая авторизация портала: эфемерный аккаунт на сессию, без паролей и внешнего IdP.

Модель: посетитель жмёт «Начать демо» (POST /login) -> создаём guest-пользователя,
выдаём случайный токен сессии (в БД только sha256-хэш), кука на .tolstik.dev.
Traefik forwardAuth дёргает /authz: валидная сессия -> 200 + заголовки X-Auth-User-*,
нет -> 302 на страницу входа с rd=исходный URL. Старые учётки чистятся по TTL
(скрипт scripts/cleanup-guests.sh на сервере), лимит числа гостей защищает БД от флуда.
"""
import hashlib
import hmac
import html
import json
import logging
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlparse

import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

DATABASE_URL = os.environ["DATABASE_URL"]  # portal_auth на общей PG
COOKIE_NAME = "guest_session"
COOKIE_DOMAIN = os.environ.get("COOKIE_DOMAIN", "tolstik.dev")
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "7"))
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "500"))
CREATE_PER_IP_PER_HOUR = int(os.environ.get("CREATE_PER_IP_PER_HOUR", "10"))
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
AUTH_SIGNING_SECRET = os.environ.get("AUTH_SIGNING_SECRET", "")
# Токен доступа к приватной статистике портала (страница /stats за Traefik basicauth):
# пустой = статистика выключена (403). Заголовок ставит nginx portal по proxy_set_header.
STATS_TOKEN = os.environ.get("STATS_TOKEN", "")


_AUTH_SIGNING_SECRET_IMPORTED = AUTH_SIGNING_SECRET


def signing_secret() -> str:
    # модуль-глобал (паттерн как ADMIN_TOKEN); если его не трогали после импорта —
    # актуальный env (может быть задан/изменён после импорта)
    if AUTH_SIGNING_SECRET != _AUTH_SIGNING_SECRET_IMPORTED:
        return AUTH_SIGNING_SECRET
    return os.environ.get("AUTH_SIGNING_SECRET", _AUTH_SIGNING_SECRET_IMPORTED)


def sign_user_id(user_id: str) -> str:
    return hmac.new(signing_secret().encode(), user_id.encode(), hashlib.sha256).hexdigest()

app = FastAPI(title="portal guest auth")

# --- Событийное логирование: одна JSON-строка в stdout на событие (без зависимостей).
# Никогда не передаём сюда токены/куки/пароли/ADMIN_TOKEN — только id, ip и причины.
logger = logging.getLogger("portal-auth")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": logging.getLevelName(level),
        "event": event,
        **fields,
    }
    logger.log(level, json.dumps(record, ensure_ascii=False, default=str))




# грубая in-memory защита от флуда созданием учёток (один инстанс сервиса)
_create_log: dict[str, list[float]] = {}


def db():
    return psycopg.connect(DATABASE_URL, autocommit=True)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


ALLOWED_RD_SUBDOMAINS = ("portal", "tasks", "support", "inbox", "warehouse", "crm", "billing", "auth", "areyoubot")


def safe_rd(raw: str | None) -> str:
    """rd принимаем только по https с allowlist-хостов своих сервисов, иначе tasks по умолчанию."""
    fallback = f"https://tasks.{COOKIE_DOMAIN}/"
    if not raw:
        return fallback
    p = urlparse(raw)
    if p.scheme != "https" or p.username or p.password:
        return fallback
    try:
        port = p.port
    except ValueError:
        return fallback
    if port is not None:
        return fallback
    allowed_hosts = {COOKIE_DOMAIN, f"www.{COOKIE_DOMAIN}"} | {
        f"{sub}.{COOKIE_DOMAIN}" for sub in ALLOWED_RD_SUBDOMAINS
    }
    if (p.hostname or "") not in allowed_hosts:
        return fallback
    return raw


def client_ip(req: Request) -> str:
    return req.headers.get("x-forwarded-for", req.client.host if req.client else "?").split(",")[0].strip()


@app.on_event("startup")
def init_schema() -> None:
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS guest_users (
                id uuid PRIMARY KEY,
                name text NOT NULL UNIQUE,
                created_at timestamptz NOT NULL DEFAULT now(),
                last_seen timestamptz NOT NULL DEFAULT now()
            );
            CREATE TABLE IF NOT EXISTS guest_sessions (
                token_hash text PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES guest_users(id) ON DELETE CASCADE,
                created_at timestamptz NOT NULL DEFAULT now(),
                expires_at timestamptz NOT NULL
            );
            CREATE TABLE IF NOT EXISTS page_visits (
                id bigserial PRIMARY KEY,
                path text NOT NULL,
                referrer_host text NOT NULL DEFAULT '',
                user_agent text NOT NULL DEFAULT '',
                created_at timestamptz NOT NULL DEFAULT now()
            );
        """)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


_PAGE_CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:#fffaf4;color:#2b1d13;
display:grid;place-items:center;min-height:100vh;margin:0;padding:20px;box-sizing:border-box}
.card{background:#fff;border:1px solid #ead9c3;border-radius:26px;padding:32px;max-width:420px;width:100%;
box-shadow:0 18px 48px rgba(95,36,16,.14)}
h2{margin:0 0 12px;font-size:24px;line-height:1.25}
p{margin:0 0 14px;line-height:1.5}
small{color:#6d5b4a}
button,.btn{background:linear-gradient(90deg,#9a3b12,#e8710a);color:#fffaf4;border:0;border-radius:999px;
padding:14px 24px;font:inherit;font-weight:700;cursor:pointer;width:100%;box-sizing:border-box;
display:block;text-align:center;text-decoration:none}
button:hover,.btn:hover{background:#e8710a}
button:focus-visible,.btn:focus-visible,a:focus-visible{outline:3px solid #9a3b12;outline-offset:2px}
a{color:#9a3b12}
""".strip()


def _html_page(title: str, inner: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>{html.escape(title, quote=True)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>{_PAGE_CSS}</style></head>
<body><div class="card">{inner}</div></body></html>""",
        status_code=status_code,
    )


def _message_page(heading: str, text: str, status_code: int) -> HTMLResponse:
    """Человекочитаемая страница ошибки вместо сырого JSON (429/503 на POST /login)."""
    inner = (
        f"<h2>{html.escape(heading)}</h2>"
        f"<p>{html.escape(text)}</p>"
        f'<p><a class="btn" href="https://portal.{html.escape(COOKIE_DOMAIN, quote=True)}/">На портал</a></p>'
        f'<p><small>Или <a href="/login">попробуйте ещё раз</a> чуть позже.</small></p>'
    )
    return _html_page(f"Portal — {heading}", inner, status_code=status_code)


@app.get("/login", response_class=HTMLResponse)
def login_page(rd: str | None = None):
    target = safe_rd(rd)
    inner = f"""
<h2>Демо-доступ без регистрации</h2>
<p>Создадим гостевой аккаунт и изолированную песочницу: ваши задачи и диалоги не увидит никто другой.</p>
<p><small>Песочница живёт {html.escape(str(SESSION_DAYS), quote=True)} дн. без активности, затем удаляется автоматически.</small></p>
<form method="post" action="/login">
<input type="hidden" name="rd" value="{html.escape(target, quote=True)}">
<button type="submit">Начать демо</button>
</form>"""
    return _html_page("Portal — гостевой доступ", inner)


@app.post("/login")
async def login(req: Request):
    ip = client_ip(req)
    now = time.time()
    hits = [t for t in _create_log.get(ip, []) if now - t < 3600]
    if len(hits) >= CREATE_PER_IP_PER_HOUR:
        log_event("rate_limited", client_ip=ip, limit=CREATE_PER_IP_PER_HOUR)
        return _message_page(
            "Слишком много попыток",
            "Похоже, вы недавно уже создавали гостевой аккаунт. Подождите немного и попробуйте ещё раз.",
            status_code=429,
        )
    form = await req.form()
    target = safe_rd(str(form.get("rd", "")))

    user_id = uuid.uuid4()
    name = f"guest-{user_id.hex[:8]}"
    token = secrets.token_urlsafe(32)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM guest_users")
        if cur.fetchone()[0] >= MAX_GUESTS:
            log_event("login_denied", reason="demo_full", client_ip=ip)
            return _message_page(
                "Демо сейчас переполнено",
                "Все гостевые песочницы временно заняты. Попробуйте чуть позже — старые песочницы "
                "удаляются автоматически.",
                status_code=503,
            )
        cur.execute("INSERT INTO guest_users (id, name) VALUES (%s, %s)", (str(user_id), name))
        cur.execute(
            "INSERT INTO guest_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + (%s || ' days')::interval)",
            (hash_token(token), str(user_id), SESSION_DAYS),
        )
    _create_log[ip] = hits + [now]
    log_event("guest_created", user_id=str(user_id), user_name=name, client_ip=ip)
    log_event("login", user_id=str(user_id), user_name=name, client_ip=ip)
    resp = RedirectResponse(target, status_code=303)
    resp.set_cookie(
        COOKIE_NAME, token, domain=f".{COOKIE_DOMAIN}", path="/",
        max_age=SESSION_DAYS * 86400, secure=True, httponly=True, samesite="lax",
    )
    return resp


@app.post("/logout")
def logout(req: Request):
    token = req.cookies.get(COOKIE_NAME)
    if token:
        with db() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM guest_sessions WHERE token_hash = %s", (hash_token(token),))
    resp = RedirectResponse(f"https://portal.{COOKIE_DOMAIN}/", status_code=303)
    resp.delete_cookie(COOKIE_NAME, domain=f".{COOKIE_DOMAIN}", path="/")
    return resp


def current_user(req: Request):
    """(id, name) гостя по куке сессии или None; заодно обновляет last_seen."""
    token = req.cookies.get(COOKIE_NAME)
    if not token:
        log_event("authz_denied", reason="no_cookie", client_ip=client_ip(req))
        return None
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT u.id, u.name, s.expires_at, u.created_at FROM guest_sessions s
            JOIN guest_users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now()
        """, (hash_token(token),))
        user = cur.fetchone()
        if user:
            cur.execute("UPDATE guest_users SET last_seen = now() WHERE id = %s", (str(user[0]),))
    if not user:
        # кука есть, но сессии нет/она протухла — один запрос не различает эти случаи;
        # сам токен в лог не пишем.
        log_event("authz_denied", reason="not_found_or_expired", client_ip=client_ip(req))
    return user


def cors_headers(req: Request) -> dict:
    """Разрешаем /me только своим поддоменам и с credentials (кука .tolstik.dev)."""
    origin = req.headers.get("origin", "")
    if origin.endswith(f".{COOKIE_DOMAIN}"):
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Vary": "Origin",
        }
    return {}


@app.get("/me")
def me(req: Request):
    """Имя текущего гостя для портал-бара в модулях (браузерный fetch с кукой)."""
    user = current_user(req)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers=cors_headers(req))
    uid, name = str(user[0]), user[1]
    expires_at = user[2] if len(user) > 2 else None
    created_at = user[3] if len(user) > 3 else None
    days_left = None
    if expires_at is not None:
        delta = expires_at - datetime.now(timezone.utc)
        days_left = max(0, delta.days)
    return JSONResponse(
        {
            "id": uid,
            "name": name,
            "email": f"{name}@guest.tolstik.dev",
            # Свои лимиты песочницы: портал-бар показывает остаток дней.
            "created_at": created_at.isoformat() if created_at is not None else None,
            "session_expires_at": expires_at.isoformat() if expires_at is not None else None,
            "days_left": days_left,
            "ttl_days": SESSION_DAYS,
        },
        headers=cors_headers(req),
    )


@app.get("/authz")
def authz(req: Request):
    """forwardAuth для Traefik: 200 + заголовки пользователя или 302 на /login?rd=..."""
    user = current_user(req)
    if not user:
        proto = req.headers.get("x-forwarded-proto", "https")
        host = req.headers.get("x-forwarded-host", "tasks." + COOKIE_DOMAIN)
        uri = req.headers.get("x-forwarded-uri", "/")
        return RedirectResponse(f"https://auth.{COOKIE_DOMAIN}/login?rd={proto}://{host}{uri}", status_code=302)
    uid, name = str(user[0]), user[1]
    headers = {
        "X-Auth-User-Id": uid,
        "X-Auth-User-Name": name,
        "X-Auth-User-Email": f"{name}@guest.tolstik.dev",
        "X-Auth-Email": f"{name}@guest.tolstik.dev",
    }
    if signing_secret():
        headers["X-Auth-Signature"] = sign_user_id(uid)
    log_event("authz_ok", user_id=uid, user_name=name, client_ip=client_ip(req))
    return JSONResponse({"ok": True}, headers=headers)


def _referrer_host(raw: str) -> str:
    """Хост источника визита — только свой домен, иначе пусто (чужие референсы не храним)."""
    try:
        host = (urlparse(raw or "").hostname or "").lower()
    except ValueError:
        return ""
    if host == COOKIE_DOMAIN or host.endswith(f".{COOKIE_DOMAIN}"):
        return host
    return ""


@app.post("/track")
async def track_visit(req: Request):
    """Бикон лендинга: фиксируем визит. Публично (без куки), но принимаем только путь '/'.

    Ответ всегда 204, чтобы эндпоинт не был оракулом; тело — маленький JSON
    {path, ref}. Злоупотребление ограничено тем же, чем остальной портал:
    строка в БД за визит, чистка старше 90 дней — в /admin/cleanup.
    """
    try:
        body = await req.json()
    except Exception:
        return Response(status_code=204)
    if not isinstance(body, dict) or body.get("path") != "/":
        return Response(status_code=204)
    ref_host = _referrer_host(str(body.get("ref") or ""))
    ua = (req.headers.get("user-agent") or "")[:200]
    try:
        with db() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO page_visits (path, referrer_host, user_agent) VALUES ('/', %s, %s)",
                (ref_host, ua),
            )
    except Exception:  # noqa: BLE001 — аналитика не должна ронять гостевой вход/страницы
        log_event("track_failed")
    return Response(status_code=204)


def _stats_token_ok(req: Request) -> bool:
    return bool(STATS_TOKEN) and hmac.compare_digest(req.headers.get("x-stats-token") or "", STATS_TOKEN)


@app.get("/admin/stats")
def admin_stats(req: Request):
    """Приватная статистика портала для страницы /stats (Traefik basicauth + этот токен).

    Заголовок X-Stats-Token ставит nginx лендинга из env; напрямую снаружи
    эндпоинт недостижим (роут auth ограничен PathRegexp без /admin/*, см. compose).
    """
    if not _stats_token_ok(req):
        log_event("admin_stats_denied", token_configured=bool(STATS_TOKEN), client_ip=client_ip(req))
        return JSONResponse({"error": "forbidden"}, status_code=403)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM page_visits")
        visits_total = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM page_visits WHERE created_at >= date_trunc('day', now())")
        visits_today = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM guest_users")
        guests_total = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM guest_users WHERE created_at >= date_trunc('day', now())")
        guests_today = cur.fetchone()[0]
        cur.execute("""
            SELECT to_char(d, 'YYYY-MM-DD') AS day,
                   (SELECT count(*) FROM page_visits v WHERE v.created_at >= d AND v.created_at < d + interval '1 day') AS visits,
                   (SELECT count(*) FROM guest_users g WHERE g.created_at >= d AND g.created_at < d + interval '1 day') AS guests
            FROM generate_series(date_trunc('day', now()) - interval '13 days', date_trunc('day', now()), interval '1 day') d
            ORDER BY d
        """)
        by_day = [{"day": str(day), "visits": int(v), "guests": int(g)} for day, v, g in cur.fetchall()]
        cur.execute("""
            SELECT referrer_host, count(*) AS n FROM page_visits
            WHERE referrer_host <> '' AND created_at >= now() - interval '30 days'
            GROUP BY referrer_host ORDER BY n DESC LIMIT 10
        """)
        top_referrers = [{"host": str(h), "visits": int(n)} for h, n in cur.fetchall()]
    log_event("admin_stats_ok", client_ip=client_ip(req))
    return {
        "visits_total": int(visits_total),
        "visits_today": int(visits_today),
        "guests_total": int(guests_total),
        "guests_today": int(guests_today),
        "by_day": by_day,
        "top_referrers": top_referrers,
    }


# --- Публичный статус сервисов (страница /status на лендинге) -------------------
# Чеки идут из auth-контейнера по внутренней сети portal_edge к health-эндпоинтам
# модулей (алиасы edge в их compose); снаружи видна только сводка up/down.
# Ответ кэшируется на 30 с, чтобы страница не превращалась в источник нагрузки.
STATUS_TARGETS = [
    ("tasks", "Задачи", "http://tasks-app:3000/api/health"),
    ("support", "Поддержка", "http://support-frontend:8080/"),
    ("inbox", "Сообщения", "http://inbox-api:8080/health"),
    ("warehouse", "Склад", "http://warehouse-backend:8080/health"),
    ("crm", "Клиенты", "http://crm:8000/healthz"),
    ("billing", "Оплата", "http://billing:8000/healthz"),
    ("areyoubot", "Ты бот?", "http://areyoubot:8000/healthz"),
]
_STATUS_CACHE: dict = {"at": 0.0, "data": None}
_STATUS_CACHE_LOCK = threading.Lock()
STATUS_CACHE_TTL_S = 30.0


def _check_one(name: str, label: str, url: str) -> dict:
    started = time.monotonic()
    http_status: int | None = None
    up = False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "portal-status-check"})
        with urllib.request.urlopen(req, timeout=2) as resp:
            resp.read(64)
            http_status = resp.status
            up = http_status < 500
    except urllib.error.HTTPError as exc:
        http_status = exc.code
        up = exc.code < 500
    except Exception:  # noqa: BLE001 — недоступность = статус down, без деталей снаружи
        up = False
    return {
        "name": name,
        "label": label,
        "status": "up" if up else "down",
        "http_status": http_status,
        "latency_ms": round((time.monotonic() - started) * 1000),
    }


@app.get("/public-status")
def public_status():
    now = time.monotonic()
    with _STATUS_CACHE_LOCK:
        if _STATUS_CACHE["data"] is not None and now - _STATUS_CACHE["at"] < STATUS_CACHE_TTL_S:
            return _STATUS_CACHE["data"]
    services: list[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        services = list(pool.map(lambda t: _check_one(*t), STATUS_TARGETS))
    auth_started = time.monotonic()
    auth_up = True
    try:
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
    except Exception:  # noqa: BLE001
        auth_up = False
    services.insert(0, {
        "name": "auth", "label": "Авторизация", "status": "up" if auth_up else "down",
        "http_status": None, "latency_ms": round((time.monotonic() - auth_started) * 1000),
    })
    data = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "services": services,
        "summary": {"up": sum(1 for s in services if s["status"] == "up"), "total": len(services)},
    }
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE["at"] = now
        _STATUS_CACHE["data"] = data
    return data


@app.post("/admin/cleanup")
def cleanup(req: Request, days: int = 7):
    """Удаляет гостей старше TTL дней без активности. Данные модулей чистятся cron-скриптом до вызова."""
    if not ADMIN_TOKEN or not hmac.compare_digest(req.headers.get("x-admin-token") or "", ADMIN_TOKEN):
        log_event("admin_cleanup_denied", reason="forbidden", client_ip=client_ip(req),
                  token_present=bool(req.headers.get("x-admin-token")))
        return JSONResponse({"error": "forbidden"}, status_code=403)
    with db() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM page_visits WHERE created_at < now() - interval '90 days'")
        cur.execute("DELETE FROM guest_sessions WHERE expires_at <= now()")
        cur.execute(
            "DELETE FROM guest_users WHERE last_seen < now() - (%s || ' days')::interval RETURNING id, name",
            (days,),
        )
        removed = cur.fetchall()
    log_event("guest_cleanup", removed_count=len(removed), days=days, client_ip=client_ip(req))
    return {"removed": [{"id": str(i), "name": n} for i, n in removed]}
