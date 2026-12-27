#!/usr/bin/env bash
# Демо-данные всех модулей одной командой (критерий приёмки docs/plan.md §6).
# Предусловия: ядро поднято (./scripts/deploy.sh), .env заполнен,
# модули задеплоены хотя бы раз (образы в GHCR, сети portal_edge/portal_pg-net существуют).
# Использование: ./scripts/seed-demo.sh [tasks|support|inbox|warehouse|auth|crm|billing]...
# Без аргументов — все модули. Скрипт идемпотентен: миграции и сиды можно гонять повторно.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Нет .env — сначала инфраструктура: cp .env.example .env && ./scripts/deploy.sh" >&2; exit 1; }
set -a; # shellcheck disable=SC1091
. ./.env; set +a

run_tasks() {
  echo "== tasks: prisma migrate deploy (one-shot из worker-образа)"
  docker compose -f modules/tasks/docker-compose.yml run --rm migrate
  # Демо-аккаунт TaskManager сидится регистрацией через API на живом сервисе
  # (в прод-образе нет tsx для pnpm db:seed — см. docs/wave1-plan.md §tasks).
  echo "   демо-аккаунт: регистрация demo@example.com при первом входе (см. лендинг)"
}

run_support() {
  echo "== support: миграции + сид (DEMO_USER_ID внутри миграций 0001-0004)"
  docker compose -f modules/support/docker-compose.yml run --rm migrate
}

run_inbox() {
  echo "== inbox: seed в SQLite volume"
  docker compose -f modules/inbox/docker-compose.yml run --rm seed
}

run_warehouse() {
  echo "== warehouse: миграции и сид админа выполняет backend при первом старте"
  echo "   убедитесь, что backend поднят: docker compose -f modules/warehouse/docker-compose.yml up -d"
  docker compose -f modules/warehouse/docker-compose.yml up -d backend
  echo "   админ: логин admin, пароль — ADMIN_PASSWORD из серверного .env (см. лендинг)"
}

run_auth() {
  echo "== auth: схема создаётся при старте сервиса (init_schema на startup)"
  docker compose -f modules/auth/docker-compose.yml up -d auth
}

run_crm() {
  echo "== crm: схема создаётся при старте сервиса (init_schema на startup); БД crm провижинится scripts/provision-wave15.sh"
  docker compose -f modules/crm/docker-compose.yml up -d crm
}

run_billing() {
  echo "== billing: схема создаётся при старте сервиса (init_schema на startup); БД billing провижинится scripts/provision-wave15.sh"
  docker compose -f modules/billing/docker-compose.yml up -d billing
}

targets=("$@")
[ ${#targets[@]} -eq 0 ] && targets=(tasks support inbox warehouse auth crm billing)
for t in "${targets[@]}"; do
  case "$t" in
    tasks|support|inbox|warehouse|auth|crm|billing) "run_$t" ;;
    *) echo "Неизвестный модуль: $t (допустимо: tasks support inbox warehouse auth crm billing)" >&2; exit 1 ;;
  esac
done
echo "seed-demo: готово (${targets[*]})"
