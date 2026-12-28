#!/usr/bin/env bash
# Деплой портала: ядро (docker compose в корне) и модули волн 1/1.5
# (modules/<m>/docker-compose.yml) — pull из GHCR, up, healthcheck.
# Перед обновлением сохраняется предыдущий образ сервиса (id+тег) в
# deploy/state/<service>.prev; откат на него: ./scripts/deploy.sh rollback <service>
# Использование:
#   ./scripts/deploy.sh                  # ядро: pull+up+healthcheck портала
#   ./scripts/deploy.sh <service>...     # модули/сервисы по таблице ниже
#   ./scripts/deploy.sh rollback <service>
# Сервисы: traefik portal postgres | auth crm billing tasks warehouse support inbox areyoubot
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Нет .env — скопируйте .env.example и заполните секреты:"; echo "  cp .env.example .env && chmod 600 .env"; exit 1; }

# service -> "compose_file|compose_services"
declare -A SVC=(
  [traefik]="docker-compose.yml|traefik"
  [portal]="docker-compose.yml|portal"
  [postgres]="docker-compose.yml|postgres"
  [auth]="modules/auth/docker-compose.yml|auth"
  [crm]="modules/crm/docker-compose.yml|crm"
  [billing]="modules/billing/docker-compose.yml|billing"
  [tasks]="modules/tasks/docker-compose.yml|app worker"
  [warehouse]="modules/warehouse/docker-compose.yml|backend frontend"
  [support]="modules/support/docker-compose.yml|backend frontend"
  [inbox]="modules/inbox/docker-compose.yml|api worker"
  [areyoubot]="modules/areyoubot/docker-compose.yml|areyoubot"
)

STATE_DIR="deploy/state"
mkdir -p "$STATE_DIR"

dc() { # dc <service> <args...> — docker compose для сервиса
  local svc="$1"; shift
  local spec="${SVC[$svc]:-}"
  [ -n "$spec" ] || { echo "Неизвестный сервис: $svc (допустимо: ${!SVC[*]})" >&2; exit 1; }
  docker compose -f "${spec%%|*}" "$@"
}

save_prev_image() { # сохранить образы ВСЕХ сервисов набора перед обновлением (state/<svc>--<s>.prev)
  local svc="$1" spec="${SVC[$svc]}" services="${spec##*|}"
  local s cid id tag
  for s in $services; do
    cid=$(dc "$svc" ps -q "$s" 2>/dev/null | head -1 || true)
    [ -z "$cid" ] && continue
    id=$(docker inspect -f '{{.Image}}' "$cid")
    tag=$(docker inspect -f '{{.Config.Image}}' "$cid")
    printf '%s %s\n' "$tag" "$id" > "$STATE_DIR/$svc--$s.prev"
    echo "$svc/$s: предыдущий образ сохранён ($tag)"
  done
}

wait_healthy() { # ждать healthy у всех сервисов набора (или хотя бы running без healthcheck)
  local svc="$1" spec="${SVC[$svc]}" services="${spec##*|}"
  for _ in $(seq 1 30); do
    local ok=1 s cid st
    for s in $services; do
      cid=$(dc "$svc" ps -q "$s" 2>/dev/null | head -1 || true)
      [ -z "$cid" ] && { ok=0; break; }
      st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}running{{end}}' "$cid")
      [ "$st" = "healthy" ] || [ "$st" = "running" ] || { ok=0; break; }
    done
    [ "$ok" = 1 ] && return 0
    sleep 2
  done
  echo "$svc не поднялся за 60с, смотрите: docker compose -f ${spec%%|*} logs" >&2
  dc "$svc" ps >&2 || true
  return 1
}

deploy_one() {
  local svc="$1" spec="${SVC[$svc]:-}"
  [ -n "$spec" ] || { echo "Неизвестный сервис: $svc (допустимо: ${!SVC[*]})" >&2; exit 1; }
  # acme.json Traefik требует права 600 и пустой файл при первом старте.
  touch deploy/acme.json; chmod 600 deploy/acme.json
  save_prev_image "$svc"
  dc "$svc" pull ${spec##*|}
  dc "$svc" up -d ${spec##*|}
  wait_healthy "$svc"
  echo "$svc OK"
  dc "$svc" ps
}

rollback_one() {
  local svc="$1" spec="${SVC[$svc]:-}"
  [ -n "$spec" ] || { echo "Неизвестный сервис: $svc" >&2; exit 1; }
  local restored=0 f tag id
  for f in "$STATE_DIR/$svc"--*.prev; do
    [ -f "$f" ] || continue
    read -r tag id < "$f"
    # state-файл — не доверенный вход: строгая валидация формата tag и image id
    [[ "$tag" =~ ^[a-z0-9./:_@-]+$ ]] || { echo "Битый state-файл $f (tag), откат прерван" >&2; exit 1; }
    [[ "$id" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "Битый state-файл $f (image id), откат прерван" >&2; exit 1; }
    docker image inspect "$id" >/dev/null 2>&1 || { echo "Образ $id ($f) уже удалён из локального хранилища — откат невозможен" >&2; exit 1; }
    echo "$svc/$f: откат на $tag"
    docker tag "$id" "$tag"
    restored=1
  done
  [ "$restored" = 1 ] || { echo "Нет сохранённых предыдущих образов для $svc" >&2; exit 1; }
  dc "$svc" up -d --force-recreate ${spec##*|}
  wait_healthy "$svc"
  echo "$svc откачен OK"
}

if [ "${1:-}" = "rollback" ]; then
  [ -n "${2:-}" ] || { echo "Использование: $0 rollback <service>" >&2; exit 1; }
  rollback_one "$2"
  exit 0
fi

if [ "$#" -eq 0 ]; then
  # прежнее поведение: ядро целиком + healthcheck лендинга
  touch deploy/acme.json; chmod 600 deploy/acme.json
  docker compose pull
  docker compose up -d
  echo "Жду healthcheck портала..."
  for _ in $(seq 1 30); do
    if docker compose exec -T portal wget -qO- http://127.0.0.1/healthz >/dev/null 2>&1; then
      echo "portal OK"; docker compose ps; exit 0
    fi
    sleep 2
  done
  echo "portal не ответил за 60с, смотрите: docker compose logs portal traefik" >&2
  docker compose ps >&2
  exit 1
fi

for svc in "$@"; do deploy_one "$svc"; done
