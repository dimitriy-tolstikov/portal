#!/usr/bin/env bash
# Полный развёртывание портала на чистом сервере (Ubuntu 24.04, root) одной командой:
# хост (docker/ufw, если нет) -> генерация секретов -> ядро -> провижининг всех БД ->
# деплой модулей из GHCR -> seed -> smoke-проверка поддоменов.
#
# Предусловия, которые скрипт не может сделать за владельца:
#   - DNS: portal.<DOMAIN> и *.​<DOMAIN> указывают на этот сервер (ACME — HTTP-01);
#   - GHCR PAT (read:packages): задаётся GHCR_TOKEN в env или вводится при запуске;
#   - миграции support: образ их не содержит (bind-mount ./db). Укажите SUPPORT_DB_DIR
#     на каталог db/ из репозитория ai-support-agent (по умолчанию /opt/support/db
#     или modules/support/db). Без него support будет пропущен с предупреждением.
# Допущение: тот же домен tolstik.dev (COOKIE_DOMAIN и гостевые email зашиты в auth).
#
# Использование:
#   sudo DOMAIN=tolstik.dev ACME_EMAIL=admin@tolstik.dev GHCR_TOKEN=ghp_xxx \
#     ./scripts/bootstrap.sh
#   SKIP_HOST=1 ./scripts/bootstrap.sh          # docker/ufw уже настроены
#   SKIP_SEED=1 ./scripts/bootstrap.sh          # без демо-данных
#   BOOTSTRAP_DRY_RUN=1 ./scripts/bootstrap.sh  # только генерация env + план (без docker)
# Идемпотентно: существующие секреты не перегенерируются, сервисы обновляются pull'ом.
set -euo pipefail
cd "$(dirname "$0")/.."

DRY_RUN="${BOOTSTRAP_DRY_RUN:-0}"
DOMAIN="${DOMAIN:-tolstik.dev}"
ACME_EMAIL="${ACME_EMAIL:-}"

run() { # run <cmd...> — в dry-run только печатаем
  if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] $*"; else "$@"; fi
}

if [ "$EUID" -ne 0 ] && [ "$DRY_RUN" != 1 ]; then
  echo "Нужен root (установка host/ufw): sudo DOMAIN=$DOMAIN ACME_EMAIL=$ACME_EMAIL $0" >&2
  exit 1
fi

# ---------- helpers для env-файлов ----------
get_kv() { # get_kv <file> <key>
  [ -f "$1" ] && grep -E "^$2=" "$1" | tail -1 | cut -d= -f2- || true
}
put_kv() { # put_kv <file> <key> <value> — записать/заменить
  local file="$1" key="$2" val="$3"
  mkdir -p "$(dirname "$file")"; touch "$file"; chmod 600 "$file"
  if grep -qE "^${key}=" "$file"; then
    sed -i "s|^${key}=.*|${key}=${val}|" "$file"
  else
    echo "${key}=${val}" >> "$file"
  fi
}
ensure_kv() { # ensure_kv <file> <key> <value> — заполнить, только если пусто/нет; печатает итог
  local cur; cur=$(get_kv "$1" "$2")
  if [ -z "$cur" ]; then put_kv "$1" "$2" "$3"; printf '%s' "$3"; else printf '%s' "$cur"; fi
}
gen() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }
fresh_or() { # fresh_or <current> <nbytes> — текущее значение или новый секрет
  [ -n "$1" ] && printf '%s' "$1" || gen "$2"
}

# ---------- 1. Секреты и env-файлы (идемпотентно) ----------
echo "== Секреты (.env в корне и modules/<m>/.env, chmod 600)"
[ -n "$ACME_EMAIL" ] || ACME_EMAIL="$(get_kv .env ACME_EMAIL)"
[ -n "$ACME_EMAIL" ] || { echo "Не задан ACME_EMAIL (env или .env)" >&2; exit 1; }

ROOT=.env
put_kv "$ROOT" DOMAIN "$DOMAIN"
put_kv "$ROOT" ACME_EMAIL "$ACME_EMAIL"
put_kv "$ROOT" POSTGRES_USER portal
put_kv "$ROOT" POSTGRES_DB portal
POSTGRES_PASSWORD=$(ensure_kv "$ROOT" POSTGRES_PASSWORD "$(gen 24)")
BILLING_SERVICE_TOKEN=$(ensure_kv "$ROOT" BILLING_SERVICE_TOKEN "$(gen 24)")
AUTH_SIGNING_SECRET=$(ensure_kv "$ROOT" AUTH_SIGNING_SECRET "$(gen 24)")
grep -q "bootstrap генерирует" "$ROOT" || \
  echo "# остальные ключи (CRM_DB_PASSWORD и т.п.) bootstrap генерирует при необходимости" >> "$ROOT"
# shellcheck disable=SC1091
set -a; . "$ROOT"; set +a

# Общие для всех модулей секреты приводим к значениям корневого .env.
shared_env() { # shared_env <file>
  put_kv "$1" DOMAIN "$DOMAIN"
  put_kv "$1" BILLING_SERVICE_TOKEN "$BILLING_SERVICE_TOKEN"
  put_kv "$1" AUTH_SIGNING_SECRET "$AUTH_SIGNING_SECRET"
}

AUTH_ENV=modules/auth/.env
shared_env "$AUTH_ENV"
AUTH_DB_PASSWORD=$(ensure_kv "$AUTH_ENV" AUTH_DB_PASSWORD "$(gen 24)")
ensure_kv "$AUTH_ENV" ADMIN_TOKEN "$(gen 24)" >/dev/null

CRM_ENV=modules/crm/.env
shared_env "$CRM_ENV"
CRM_DB_PASSWORD=$(ensure_kv "$CRM_ENV" CRM_DB_PASSWORD "$(gen 24)")

BILLING_ENV=modules/billing/.env
shared_env "$BILLING_ENV"
BILLING_DB_PASSWORD=$(ensure_kv "$BILLING_ENV" BILLING_DB_PASSWORD "$(gen 24)")

TASKS_ENV=modules/tasks/.env
shared_env "$TASKS_ENV"
TASKMANAGER_DB_PASSWORD=$(ensure_kv "$TASKS_ENV" TASKMANAGER_DB_PASSWORD "$(gen 24)")
ensure_kv "$TASKS_ENV" SESSION_SECRET "$(gen 32)" >/dev/null

WAREHOUSE_ENV=modules/warehouse/.env
shared_env "$WAREHOUSE_ENV"
WAREHOUSE_DB_PASSWORD=$(ensure_kv "$WAREHOUSE_ENV" WAREHOUSE_DB_PASSWORD "$(gen 24)")
JWT_KEY=$(ensure_kv "$WAREHOUSE_ENV" JWT_KEY "$(gen 32)")
ADMIN_PASSWORD=$(ensure_kv "$WAREHOUSE_ENV" ADMIN_PASSWORD "$(gen 12)")
echo "   warehouse admin: логин admin, пароль — в $WAREHOUSE_ENV (ADMIN_PASSWORD)"

SUPPORT_ENV=modules/support/.env
shared_env "$SUPPORT_ENV"
put_kv "$SUPPORT_ENV" PG_SUPERUSER portal
put_kv "$SUPPORT_ENV" PG_SUPERPASSWORD "$POSTGRES_PASSWORD"
ensure_kv "$SUPPORT_ENV" POSTGRES_APP_PASSWORD "$(gen 24)" >/dev/null
ensure_kv "$SUPPORT_ENV" WEBHOOK_SECRET "$(gen 24)" >/dev/null

INBOX_ENV=modules/inbox/.env
shared_env "$INBOX_ENV"
ensure_kv "$INBOX_ENV" HOOK_TOKEN "$(gen 24)" >/dev/null
ensure_kv "$INBOX_ENV" INBOX_UI_TOKEN "$(gen 24)" >/dev/null

export AUTH_DB_PASSWORD CRM_DB_PASSWORD BILLING_DB_PASSWORD TASKMANAGER_DB_PASSWORD \
  WAREHOUSE_DB_PASSWORD JWT_KEY ADMIN_PASSWORD POSTGRES_PASSWORD BILLING_SERVICE_TOKEN \
  AUTH_SIGNING_SECRET

if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] дальше были бы: host, GHCR login, deploy ядра, провижининг БД, модули, seed, smoke"
  exit 0
fi

# ---------- 2. Хост: docker + firewall (пропуск при SKIP_HOST=1) ----------
if [ "${SKIP_HOST:-0}" != 1 ]; then
  echo "== Хост: docker, ufw"
  if ! command -v docker >/dev/null 2>&1; then
    apt-get update -y
    DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 ufw openssl
    systemctl enable --now docker
  fi
  command -v docker >/dev/null 2>&1 || command -v docker-compose >/dev/null 2>&1 || {
    echo "docker не установлен и не поставился" >&2; exit 1; }
  if command -v ufw >/dev/null 2>&1; then
    # SSH разрешаем ДО включения файрвола, иначе можно закрыться снаружи.
    ufw allow OpenSSH >/dev/null 2>&1 || ufw allow 22/tcp
    ufw allow 80/tcp >/dev/null
    ufw allow 443/tcp >/dev/null
    ufw --force enable >/dev/null
  fi
fi
docker compose version >/dev/null 2>&1 || docker-compose version >/dev/null 2>&1 || {
  echo "Нужен docker compose v2 (apt: docker-compose-v2)" >&2; exit 1; }

# ---------- 3. GHCR login (пакеты приватные) ----------
echo "== GHCR login"
if docker manifest inspect ghcr.io/dimitriy-tolstikov/portal:demo >/dev/null 2>&1; then
  echo "   уже залогинены / образ доступен"
else
  TOKEN="${GHCR_TOKEN:-}"
  if [ -z "$TOKEN" ]; then
    read -rsp "GHCR PAT (read:packages): " TOKEN; echo
  fi
  [ -n "$TOKEN" ] || { echo "GHCR_TOKEN не задан и не введён" >&2; exit 1; }
  printf '%s' "$TOKEN" | docker login ghcr.io -u dimitriy-tolstikov --password-stdin
fi

# ---------- 4. Ядро (Traefik/Postgres/лендинг) — создаёт внешние сети ----------
echo "== Ядро"
run ./scripts/deploy.sh

# ---------- 5. Провижининг БД всех волн ----------
echo "== Провижининг PostgreSQL (portal_auth, taskmanager, warehouse, ai_support)"
provision_db() { # provision_db <db> <user> <password> — роль (кроме superuser) + база
  local db="$1" user="$2" pw="${3:-}"
  docker exec -i portal-postgres-1 psql -U "${POSTGRES_USER:-portal}" -d "${POSTGRES_DB:-portal}" \
    -v ON_ERROR_STOP=1 -v PW="$pw" <<SQL
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', '$user', :'PW')
WHERE '$user' != 'portal' AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$user')\gexec
SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', '$user', :'PW')
WHERE '$user' != 'portal' AND :'PW' != ''\gexec
SELECT 'CREATE DATABASE $db OWNER $user'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$db')\gexec
SQL
  echo "   $db: готова"
}
provision_db portal_auth portal_auth "$AUTH_DB_PASSWORD"
provision_db taskmanager taskmanager "$TASKMANAGER_DB_PASSWORD"
provision_db warehouse warehouse "$WAREHOUSE_DB_PASSWORD"
provision_db ai_support portal ""   # миграции support создают app_user сами, ходят суперюзером
run ./scripts/provision-wave15.sh   # crm + billing (пароли уже в env/.env модулей)

# ---------- 6. support: миграции bind-mount'ом (в образ не зашиты) ----------
MODULES="auth tasks warehouse inbox crm billing"
SUPPORT_DB_SRC="${SUPPORT_DB_DIR:-}"
[ -n "$SUPPORT_DB_SRC" ] || { [ -d /opt/support/db ] && SUPPORT_DB_SRC=/opt/support/db || SUPPORT_DB_SRC=modules/support/db; }
if [ -d "$SUPPORT_DB_SRC" ]; then
  if [ "$SUPPORT_DB_SRC" != "modules/support/db" ]; then
    echo "== support: копирую миграции $SUPPORT_DB_SRC -> modules/support/db"
    mkdir -p modules/support/db; cp -r "$SUPPORT_DB_SRC"/. modules/support/db/
  fi
  MODULES="$MODULES support"
else
  echo "!! support ПРОПУЩЕН: нет миграций (SUPPORT_DB_DIR=$SUPPORT_DB_SRC)" >&2
  echo "   Скопируйте db/ из ai-support-agent: SUPPORT_DB_DIR=/path/to/db ./scripts/bootstrap.sh" >&2
fi

# ---------- 7. Модули из GHCR ----------
echo "== Модули: $MODULES"
run ./scripts/deploy.sh $MODULES

# ---------- 8. Демо-данные ----------
if [ "${SKIP_SEED:-0}" = 1 ]; then
  echo "== Seed пропущен (SKIP_SEED=1)"
else
  echo "== Seed демо-данных"
  run ./scripts/seed-demo.sh
fi

# ---------- 9. Smoke: каждый поддомен отвечает не-502 ----------
echo "== Smoke (https://<sub>.$DOMAIN)"
for sub in portal auth tasks support inbox warehouse crm billing; do
  code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 10 "https://$sub.$DOMAIN/" || echo "000")
  case "$code" in
    200|301|302|303|307|308) echo "   $sub.$DOMAIN -> $code OK" ;;
    *) echo "   !! $sub.$DOMAIN -> $code (сертификат/деплой мог ещё не подняться, проверьте docker ps)" ;;
  esac
done
echo "bootstrap: готово. RHCR-доступ, DNS и сертификаты — см. docs/runbook.md"
