#!/usr/bin/env bash
# Провижининг БД волны 1.5 (crm, billing) на общей PG портала: роли и базы,
# если их ещё нет. Идемпотентно. Пароли берутся из env /opt/<module>/.env
# (CRM_DB_PASSWORD / BILLING_DB_PASSWORD) — те же, что использует compose модуля.
# Использование (на сервере, ядро поднято):
#   ./scripts/provision-wave15.sh            # из /opt/crm/.env и /opt/billing/.env
#   CRM_DB_PASSWORD=... BILLING_DB_PASSWORD=... ./scripts/provision-wave15.sh
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Нет .env — сначала инфраструктура: cp .env.example .env && ./scripts/deploy.sh" >&2; exit 1; }
set -a; . ./.env; set +a

pw_from() { # pw_from <envfile> <var> — значение VAR из env-файла модуля, если не задано в окружении
  local file="$1" var="$2" current=""
  current=$(printenv "$var" || true)
  if [ -z "$current" ] && [ -f "$file" ]; then
    current=$(grep -E "^${var}=" "$file" | tail -1 | cut -d= -f2- || true)
  fi
  [ -n "$current" ] || { echo "Не задан $var (ни в окружении, ни в $file)" >&2; exit 1; }
  printf '%s' "$current"
}

CRM_PW=$(pw_from modules/crm/.env CRM_DB_PASSWORD || pw_from /opt/crm/.env CRM_DB_PASSWORD)
BILLING_PW=$(pw_from modules/billing/.env BILLING_DB_PASSWORD || pw_from /opt/billing/.env BILLING_DB_PASSWORD)

provision() { # provision <db> <user> <password>
  local db="$1" user="$2" pw="$3"
  docker exec -i portal-postgres-1 psql -U "${POSTGRES_USER:-portal}" -d "${POSTGRES_DB:-portal}" -v ON_ERROR_STOP=1 -v PW="$pw" <<SQL
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', '$user', :'PW')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$user')\gexec
ALTER ROLE $user WITH LOGIN PASSWORD :'PW';
SELECT 'CREATE DATABASE $db OWNER $user'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$db')\gexec
GRANT ALL ON DATABASE $db TO $user;
SQL
  echo "$db: готова (роль $user)"
}

provision crm crm "$CRM_PW"
provision billing billing "$BILLING_PW"
echo "provision-wave15: готово"
