#!/usr/bin/env bash
# Деплой минимального ядра: pull образов, up, проверка healthz лендинга.
# Использование: ./scripts/deploy.sh [service...]
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Нет .env — скопируйте .env.example и заполните секреты:"; echo "  cp .env.example .env && chmod 600 .env"; exit 1; }

# acme.json Traefik требует права 600 и пустой файл при первом старте.
touch deploy/acme.json
chmod 600 deploy/acme.json

docker compose pull "$@"
docker compose up -d "$@"

echo "Жду healthcheck портала..."
for _ in $(seq 1 30); do
  if docker compose exec -T portal wget -qO- http://127.0.0.1/healthz >/dev/null 2>&1; then
    echo "portal OK"
    docker compose ps
    exit 0
  fi
  sleep 2
done
echo "portal не ответил за 60с, смотрите: docker compose logs portal traefik" >&2
docker compose ps >&2
exit 1
