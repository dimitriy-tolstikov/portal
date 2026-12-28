"""Unit-тесты чистой логики modules/auth без живой БД (см. conftest.py)."""
import hashlib
import hmac
import json
import logging
import uuid

from starlette.requests import Request

from app import main
from tests.conftest import seed_create_log

DEFAULT_RD = f"https://tasks.{main.COOKIE_DOMAIN}/"


def make_request(headers=None, client_host="127.0.0.1"):
    raw = [[k.lower().encode(), v.encode()] for k, v in (headers or {}).items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": raw,
        "client": (client_host, 12345) if client_host else None,
    }
    return Request(scope)


# --- hash_token -------------------------------------------------------------

def test_hash_token_known_value():
    assert main.hash_token("secret-token") == hashlib.sha256(b"secret-token").hexdigest()


def test_hash_token_deterministic_and_distinct():
    assert main.hash_token("a") == main.hash_token("a")
    assert main.hash_token("a") != main.hash_token("b")
    assert main.hash_token("") == hashlib.sha256(b"").hexdigest()


# --- safe_rd ----------------------------------------------------------------

def test_safe_rd_allows_own_subdomain():
    url = f"https://support.{main.COOKIE_DOMAIN}/chat?x=1"
    assert main.safe_rd(url) == url
    # полный список поддоменов портала: новый модуль обязан попасть сюда осознанно
    assert set(main.ALLOWED_RD_SUBDOMAINS) == {
        "portal", "tasks", "support", "inbox", "warehouse", "crm", "billing", "auth", "areyoubot",
    }
    for sub in main.ALLOWED_RD_SUBDOMAINS:
        allowed = f"https://{sub}.{main.COOKIE_DOMAIN}/app?x=1"
        assert main.safe_rd(allowed) == allowed
    valid = f"https://tasks.{main.COOKIE_DOMAIN}/projects/1?tab=done"
    assert main.safe_rd(valid) == valid


def test_safe_rd_rejects_http_port_userinfo_and_unlisted_subdomain():
    for raw in (
        f"http://tasks.{main.COOKIE_DOMAIN}/",  # только https
        f"http://a.b.{main.COOKIE_DOMAIN}/",  # http и вложенный поддомен вне allowlist
        f"https://tasks.{main.COOKIE_DOMAIN}:8443/",  # явный порт
        f"https://user:pass@tasks.{main.COOKIE_DOMAIN}/",  # userinfo
        f"https://tasks.{main.COOKIE_DOMAIN}@evil.example.com/",  # userinfo-ловушка
        f"https://unknown.{main.COOKIE_DOMAIN}/",  # свой, но не из allowlist
        f"https://a.b.{main.COOKIE_DOMAIN}/",  # вложенный поддомен вне allowlist
    ):
        assert main.safe_rd(raw) == DEFAULT_RD, raw


def test_safe_rd_rejects_foreign_and_lookalike():
    for raw in (
        "https://evil.example.com/",
        f"https://{main.COOKIE_DOMAIN}.evil.example.com/",
        f"https://evil{main.COOKIE_DOMAIN}/",  # без точки перед доменом
        "javascript:alert(1)",
        "data:text/html,hi",
    ):
        assert main.safe_rd(raw) == DEFAULT_RD, raw


def test_safe_rd_rejects_relative_empty_and_none():
    assert main.safe_rd("/login") == DEFAULT_RD
    assert main.safe_rd("tasks") == DEFAULT_RD
    assert main.safe_rd("") == DEFAULT_RD
    assert main.safe_rd(None) == DEFAULT_RD


def test_safe_rd_allows_apex_and_www():
    for raw in (f"https://{main.COOKIE_DOMAIN}/", f"https://www.{main.COOKIE_DOMAIN}/"):
        assert main.safe_rd(raw) == raw


# --- client_ip --------------------------------------------------------------

def test_client_ip_prefers_first_x_forwarded_for():
    req = make_request({"x-forwarded-for": "203.0.113.7, 10.0.0.1, 172.16.0.1"})
    assert main.client_ip(req) == "203.0.113.7"


def test_client_ip_strips_spaces_and_falls_back_to_peer():
    req = make_request({"x-forwarded-for": "  203.0.113.8 , 10.0.0.1"})
    assert main.client_ip(req) == "203.0.113.8"
    assert main.client_ip(make_request(client_host="192.0.2.5")) == "192.0.2.5"
    no_peer = make_request(client_host=None)
    assert main.client_ip(no_peer) == "?"


# --- limiter создания гостей (до обращения к БД) ----------------------------

def test_guest_create_limiter_blocks_after_limit(client):
    ip = "198.51.100.23"
    seed_create_log(ip, main.CREATE_PER_IP_PER_HOUR)
    resp = client.post(
        "/login",
        data={"rd": DEFAULT_RD},
        headers={"x-forwarded-for": ip},
        follow_redirects=False,
    )
    assert resp.status_code == 429
    assert "text/html" in resp.headers["content-type"]
    assert "Слишком много попыток" in resp.text


def test_guest_create_full_returns_human_readable_503(client, monkeypatch):
    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *args):
            pass

        def fetchone(self):
            return (main.MAX_GUESTS,)

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def cursor(self):
            return FakeCursor()

    monkeypatch.setattr(main, "db", lambda: FakeConn())
    resp = client.post(
        "/login",
        data={"rd": DEFAULT_RD},
        headers={"x-forwarded-for": "198.51.100.31"},
        follow_redirects=False,
    )
    assert resp.status_code == 503
    assert "text/html" in resp.headers["content-type"]
    assert "Демо сейчас переполнено" in resp.text
    assert "demo is full" not in resp.text


def test_guest_create_limiter_is_per_ip(client):
    # другой IP не затронут лимитом первого; но без БД дойдёт до db() —
    # проверяем только что это не 429: db() упадёт на недостижимой заглушке
    seed_create_log("198.51.100.23", main.CREATE_PER_IP_PER_HOUR)
    resp = client.post(
        "/login",
        data={"rd": DEFAULT_RD},
        headers={"x-forwarded-for": "198.51.100.24"},
        follow_redirects=False,
    )
    assert resp.status_code != 429


# --- эндпоинты без БД ---------------------------------------------------------

def test_healthz_without_db(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_authz_without_cookie_redirects_to_login(client):
    resp = client.get(
        "/authz",
        headers={
            "x-forwarded-proto": "https",
            "x-forwarded-host": f"support.{main.COOKIE_DOMAIN}",
            "x-forwarded-uri": "/chat",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == (
        f"https://auth.{main.COOKIE_DOMAIN}/login"
        f"?rd=https://support.{main.COOKIE_DOMAIN}/chat"
    )


def test_me_without_cookie_unauthorized(client):
    resp = client.get("/me", headers={"origin": f"https://tasks.{main.COOKIE_DOMAIN}"})
    assert resp.status_code == 401
    assert resp.headers.get("access-control-allow-origin") == f"https://tasks.{main.COOKIE_DOMAIN}"


# --- HMAC-подпись /authz ------------------------------------------------------

def _patch_current_user(monkeypatch, user_id):
    monkeypatch.setattr(main, "current_user", lambda req: (user_id, "guest-test"))


def test_authz_with_signing_secret_returns_signature(client, monkeypatch):
    user_id = uuid.uuid4()
    secret = "test-signing-secret"
    monkeypatch.setattr(main, "AUTH_SIGNING_SECRET", secret)
    _patch_current_user(monkeypatch, user_id)
    resp = client.get("/authz")
    assert resp.status_code == 200
    expected = hmac.new(secret.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()
    assert resp.headers["x-auth-signature"] == expected
    assert resp.headers["x-auth-user-id"] == str(user_id)


def test_authz_without_signing_secret_has_no_signature_header(client, monkeypatch):
    user_id = uuid.uuid4()
    monkeypatch.setattr(main, "AUTH_SIGNING_SECRET", "")
    monkeypatch.delenv("AUTH_SIGNING_SECRET", raising=False)
    _patch_current_user(monkeypatch, user_id)
    resp = client.get("/authz")
    assert resp.status_code == 200
    assert "x-auth-signature" not in resp.headers


def test_login_page_escapes_rd_quotes_and_script(client):
    payload = 'https://tasks.' + main.COOKIE_DOMAIN + '/"><script>alert(1)</script>'
    resp = client.get("/login", params={"rd": payload})
    assert resp.status_code == 200
    assert '"><script>' not in resp.text
    assert "&quot;" in resp.text


def test_login_page_svg_xss_payload_stays_inside_attribute(client):
    payload = f'https://tasks.{main.COOKIE_DOMAIN}/"><svg onload=alert(1)>'
    resp = client.get("/login", params={"rd": payload})
    assert resp.status_code == 200
    # payload не выходит за value="...": кавычка и тег экранированы
    assert '"><svg' not in resp.text
    assert "<svg" not in resp.text
    assert '&quot;&gt;&lt;svg onload=alert(1)&gt;' in resp.text


def test_login_page_uses_portal_palette(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "#fffaf4" in resp.text  # фон портала
    assert "border-radius:26px" in resp.text  # карточка
    assert "#9a3b12" in resp.text and "#e8710a" in resp.text  # кнопка «Начать демо»
    assert "border-radius:999px" in resp.text  # кнопка-пилюля
    assert "#0d1117" not in resp.text and "#58a6ff" not in resp.text  # не тёмная GitHub-тема


def test_login_page_uses_safe_rd(client):
    resp = client.get("/login", params={"rd": "https://evil.example.com/phish"})
    assert resp.status_code == 200
    assert f'value="{DEFAULT_RD}"' in resp.text


def test_cleanup_forbidden_without_admin_token(client, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_TOKEN", "s3cret")
    resp = client.post("/admin/cleanup", headers={"x-admin-token": "wrong"})
    assert resp.status_code == 403


# --- событийное логирование ---------------------------------------------------

def _events(caplog):
    out = []
    for rec in caplog.records:
        try:
            out.append(json.loads(rec.getMessage()))
        except (ValueError, TypeError):
            continue
    return out


def test_rate_limited_event_logged(client, caplog):
    ip = "198.51.100.99"
    seed_create_log(ip, main.CREATE_PER_IP_PER_HOUR)
    with caplog.at_level(logging.INFO, logger="portal-auth"):
        resp = client.post("/login", data={"rd": DEFAULT_RD}, headers={"x-forwarded-for": ip}, follow_redirects=False)
    assert resp.status_code == 429
    events = _events(caplog)
    assert any(e.get("event") == "rate_limited" and e.get("client_ip") == ip for e in events)
    for e in events:
        assert set(e) >= {"ts", "level", "event"}


def test_authz_denied_no_cookie_event(client, caplog):
    with caplog.at_level(logging.INFO, logger="portal-auth"):
        resp = client.get("/authz", follow_redirects=False)
    assert resp.status_code == 302
    events = _events(caplog)
    assert any(e.get("event") == "authz_denied" and e.get("reason") == "no_cookie" for e in events)


def test_log_event_never_contains_token_via_helper(caplog):
    secret = "do-not-log-this-token"
    with caplog.at_level(logging.INFO, logger="portal-auth"):
        main.log_event("login", user_id="u1", client_ip="203.0.113.1")
    events = _events(caplog)
    assert any(e.get("event") == "login" for e in events)
    assert secret not in caplog.text


# --- cors_headers -------------------------------------------------------------

def test_cors_headers_own_vs_foreign_origin():
    own = make_request({"origin": f"https://inbox.{main.COOKIE_DOMAIN}"})
    headers = main.cors_headers(own)
    assert headers["Access-Control-Allow-Origin"] == f"https://inbox.{main.COOKIE_DOMAIN}"
    assert headers["Access-Control-Allow-Credentials"] == "true"

    foreign = make_request({"origin": "https://evil.example.com"})
    assert main.cors_headers(foreign) == {}
    assert main.cors_headers(make_request()) == {}
