"""Unit-тесты чистой логики modules/auth без живой БД (см. conftest.py)."""
import hashlib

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
    nested = f"http://a.b.{main.COOKIE_DOMAIN}/"
    assert main.safe_rd(nested) == nested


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


def test_safe_rd_rejects_apex_domain():
    # текущее поведение: netloc должен заканчиваться на ".<domain>"
    assert main.safe_rd(f"https://{main.COOKIE_DOMAIN}/") == DEFAULT_RD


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
    assert "too many" in resp.text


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


def test_login_page_uses_safe_rd(client):
    resp = client.get("/login", params={"rd": "https://evil.example.com/phish"})
    assert resp.status_code == 200
    assert f'value="{DEFAULT_RD}"' in resp.text


def test_cleanup_forbidden_without_admin_token(client, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_TOKEN", "s3cret")
    resp = client.post("/admin/cleanup", headers={"x-admin-token": "wrong"})
    assert resp.status_code == 403


# --- cors_headers -------------------------------------------------------------

def test_cors_headers_own_vs_foreign_origin():
    own = make_request({"origin": f"https://inbox.{main.COOKIE_DOMAIN}"})
    headers = main.cors_headers(own)
    assert headers["Access-Control-Allow-Origin"] == f"https://inbox.{main.COOKIE_DOMAIN}"
    assert headers["Access-Control-Allow-Credentials"] == "true"

    foreign = make_request({"origin": "https://evil.example.com"})
    assert main.cors_headers(foreign) == {}
    assert main.cors_headers(make_request()) == {}
