"""Env и фикстуры для unit-тестов без живой БД.

main.py требует DATABASE_URL при импорте (os.environ["DATABASE_URL"]) и на
startup создаёт таблицы; тесты не должны ходить в Postgres, поэтому:
- DATABASE_URL задаём заглушкой ДО импорта app.main;
- TestClient используем без контекстного менеджера (with), чтобы не запускать startup/lifespan.
"""
import os
import sys
import time

# до любого импорта app.main
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/portal_auth")
os.environ.setdefault("COOKIE_DOMAIN", "tolstik.dev")
os.environ.setdefault("ADMIN_TOKEN", "")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture()
def client():
    # без `with`: startup (создание таблиц через db()) не выполняется
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def clear_create_log():
    main._create_log.clear()
    yield
    main._create_log.clear()


def seed_create_log(ip: str, hits: int):
    now = time.time()
    main._create_log[ip] = [now] * hits
