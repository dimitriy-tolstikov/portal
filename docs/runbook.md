# Runbook портала

Краткая эксплуатация. Архитектура, состав модулей и лимиты — в [plan.md](plan.md).

## Первый деплой на чистый сервер (Ubuntu 24.04)

```bash
# Docker + фаервол: наружу только SSH и Traefik 80/443
sudo apt update && sudo apt install -y docker.io docker-compose-v2 ufw
sudo ufw allow 22/tcp && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw enable

git clone <repo-url> portal && cd portal
cp .env.example .env && chmod 600 .env   # DOMAIN, ACME_EMAIL, POSTGRES_PASSWORD
./scripts/deploy.sh
```

DNS на сервере нужен заранее: `portal.<DOMAIN>` (ACME ходит по HTTP-01 на порт 80).
Локальная проверка без домена: в `.env` любой `DOMAIN`, затем
`curl -k --resolve portal.<DOMAIN>:443:127.0.0.1 https://portal.<DOMAIN>/healthz` —
сертификат самоподписный временный, лендинг должен ответить `ok`.

## Деплой модуля

```bash
./scripts/deploy.sh <service>   # pull из GHCR, up -d, healthcheck; откат — предыдущий тег
```

На сервере образы не собираются (билды — GitHub Actions → GHCR).

## Проверка здоровья

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
docker stats --no-stream
curl -fs https://tasks.<domain>/api/health
df -h /   # алерт при > 85%
```

## Перезапуск после ребута

Все сервисы с `restart: unless-stopped` поднимаются сами. Проверка — `docker ps`
через 2 минуты после загрузки.

## Бэкап и восстановление

- Ночной `pg_dump` общего PostgreSQL + SQLite-модулей, ротация 7 дней, копия вне сервера.
- Восстановление: `psql < dump.sql` в нужный контейнер; SQLite — копированием файла в volume.
- Восстановление проверяется вручную перед первым публичным показом.

## Секреты

- `.env*` в git запрещены (см. `.gitignore`), на сервере — `chmod 600`.
- Ротация: поменять в `.env`, передеплоить сервис, старые значения не переиспользовать.

## Частые проблемы

| Симптом | Что смотреть |
|---|---|
| Модуль отдаёт 502 | `docker logs <service>`, healthcheck, не поднялся ли после OOM (`dmesg \| grep -i oom`) |
| Диск забит | `docker system df`, логи (`log max-size 10m × 3` уже в compose), `image prune` |
| Не пускает SSO | oauth2-proxy логи, кука `*.domain`, срок сессии |
| Медленный деплой/билд | Сборка случайно идёт на сервере — образы только из GHCR |
