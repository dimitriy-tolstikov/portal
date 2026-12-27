"""Гостевая авторизация портала: эфемерный аккаунт на сессию, без паролей и внешнего IdP.

Модель: посетитель жмёт «Начать демо» (POST /login) -> создаём guest-пользователя,
выдаём случайный токен сессии (в БД только sha256-хэш), кука на .tolstik.dev.
Traefik forwardAuth дёргает /authz: валидная сессия -> 200 + заголовки X-Auth-User-*,
нет -> 302 на страницу входа с rd=исходный URL. Старые учётки чистятся по TTL
(скрипт scripts/cleanup-guests.sh на сервере), лимит числа гостей защищает БД от флуда.
"""
import hashlib
import os
import secrets
import time
import uuid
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

app = FastAPI(title="portal guest auth")

# грубая in-memory защита от флуда созданием учёток (один инстанс сервиса)
_create_log: dict[str, list[float]] = {}


def db():
    return psycopg.connect(DATABASE_URL, autocommit=True)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def safe_rd(raw: str | None) -> str:
    """rd принимаем только для своих поддоменов, иначе tasks по умолчанию."""
    if not raw:
        return f"https://tasks.{COOKIE_DOMAIN}/"
    p = urlparse(raw)
    if p.scheme not in ("http", "https") or not p.netloc.endswith(f".{COOKIE_DOMAIN}"):
        return f"https://tasks.{COOKIE_DOMAIN}/"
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
        """)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/login", response_class=HTMLResponse)
def login_page(rd: str | None = None):
    target = safe_rd(rd)
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Portal — гостевой доступ</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font-family:system-ui,sans-serif;background:#0d1117;color:#e6edf3;display:grid;place-items:center;min-height:100vh;margin:0}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:14px;padding:28px;max-width:420px}}
button{{background:#58a6ff;border:0;border-radius:10px;padding:12px 20px;font-weight:700;cursor:pointer;width:100%}}
small{{color:#9aa7b4}}</style></head>
<body><div class="card">
<h2>Демо-доступ без регистрации</h2>
<p>Создадим гостевой аккаунт и изолированную песочницу: ваши задачи и диалоги не увидит никто другой.</p>
<p><small>Песочница живёт {SESSION_DAYS} дн. без активности, затем удаляется автоматически.</small></p>
<form method="post" action="/login">
<input type="hidden" name="rd" value="{target}">
<button type="submit">Начать демо</button>
</form></div></body></html>"""


@app.post("/login")
async def login(req: Request):
    ip = client_ip(req)
    now = time.time()
    hits = [t for t in _create_log.get(ip, []) if now - t < 3600]
    if len(hits) >= CREATE_PER_IP_PER_HOUR:
        return JSONResponse({"error": "too many creations, try later"}, status_code=429)
    form = await req.form()
    target = safe_rd(str(form.get("rd", "")))

    user_id = uuid.uuid4()
    name = f"guest-{user_id.hex[:8]}"
    token = secrets.token_urlsafe(32)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM guest_users")
        if cur.fetchone()[0] >= MAX_GUESTS:
            return JSONResponse({"error": "demo is full, try later"}, status_code=503)
        cur.execute("INSERT INTO guest_users (id, name) VALUES (%s, %s)", (str(user_id), name))
        cur.execute(
            "INSERT INTO guest_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + (%s || ' days')::interval)",
            (hash_token(token), str(user_id), SESSION_DAYS),
        )
    _create_log[ip] = hits + [now]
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
        return None
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT u.id, u.name FROM guest_sessions s
            JOIN guest_users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > now()
        """, (hash_token(token),))
        user = cur.fetchone()
        if user:
            cur.execute("UPDATE guest_users SET last_seen = now() WHERE id = %s", (str(user[0]),))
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
    return JSONResponse(
        {"id": uid, "name": name, "email": f"{name}@guest.tolstik.dev"},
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
    return JSONResponse({"ok": True}, headers={
        "X-Auth-User-Id": uid,
        "X-Auth-User-Name": name,
        "X-Auth-User-Email": f"{name}@guest.tolstik.dev",
        "X-Auth-Email": f"{name}@guest.tolstik.dev",
    })


@app.post("/admin/cleanup")
def cleanup(req: Request, days: int = 7):
    """Удаляет гостей старше TTL дней без активности. Данные модулей чистятся cron-скриптом до вызова."""
    if not ADMIN_TOKEN or req.headers.get("x-admin-token") != ADMIN_TOKEN:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    with db() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM guest_sessions WHERE expires_at <= now()")
        cur.execute(
            "DELETE FROM guest_users WHERE last_seen < now() - (%s || ' days')::interval RETURNING id, name",
            (days,),
        )
        removed = cur.fetchall()
    return {"removed": [{"id": str(i), "name": n} for i, n in removed]}
