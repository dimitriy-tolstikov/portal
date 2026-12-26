# План портала: развёртывание проектов на одном сервере

Дата: 2026-12-27. Сервер: **4 vCPU / 8 ГБ RAM / 80 ГБ NVMe**, Ubuntu 24.04 + Docker.
DocMind в первую очередь не входит: будет переписан на облачные LLM (фаза 3).

## 1. Состав по волнам

### Волна 1 — ядро (всегда поднято, суммарно ~2,5 ГБ idle)

| Поддомен | Проект | Стек | RAM |
|---|---|---|---|
| `portal.` | новый публичный репозиторий `portal` (лендинг на базе portfolio) | статика + Traefik | ~100 МБ |
| `tasks.` | TaskManager | Next.js + worker + PG | ~0,7 ГБ |
| `support.` | ai-support-agent (текст, profile `demo` без Asterisk) | FastAPI + PG + SSE | ~0,45 ГБ |
| `inbox.` | messenger-inbox-llm-demo | FastAPI + worker, SQLite | ~0,2 ГБ |
| `warehouse.` | WarehouseSystem | .NET 9 + PG + React | ~0,55 ГБ |

Статика `retail-network-sim` и `portfolio` остаются на GitHub Pages (0 ГБ на сервере),
`smart-logistic-auctions` — туда же или в общий nginx портала.

### Волна 2 — по возможности

- `task-api-test` (.NET + RabbitMQ, ~0,45 ГБ) — профиль compose `extra`.
- `assistent` lite: только Control UI с демо-БД, без Telegram-бота и без запуска
  агентных воркеров наружу; отдельная изолированная копия БД, read-only доступ.
- Улучшение ai-support: телефония (Asterisk) за отдельным profile, UDP-порты RTP
  только по необходимости.

### Волна 3 — позже

- DocMind на облачных LLM: FastAPI + pgvector вместо llama.cpp/Qdrant (~0,4 ГБ).
- `microservices` (.NET + Kafka/RabbitMQ): поднимать on-demand profile'ом,
  heap JVM ужат до 256–512 МБ (`KAFKA_HEAP_OPTS`, `JAVA_TOOL_OPTIONS`); в покое не работает.
- `geotracker` (GeoServer Java) — не селить на этот сервер.

## 2. Архитектура хоста

```
Интернет → DNS (*.domain) → Traefik :80/:443 (Let's Encrypt)
                              ├─ forwardAuth → oauth2-proxy (сессия-кука на .domain)
                              ├─ portal.      → лендинг (nginx, статика)
                              ├─ tasks.       → TaskManager app
                              ├─ support.     → ai-support backend/frontend
                              ├─ inbox.       → messenger api (+ UI)
                              └─ warehouse.   → WarehouseSystem front/back
Сети: edge (traefik) · pg-net (общий PostgreSQL) · per-app backend-сети
```

Принципы:

1. **Порты приложений наружу не публикуются** — только Traefik на 80/443, сервисы
   слушают внутри docker-сетей. Доступ без логина невозможен даже при прямом IP.
2. **Один PostgreSQL 16-alpine** на все проекты волны 1 (отдельные БД и юзеры:
   `taskmanager`, `aisupport`, `warehouse`). Экономия ~0,3 ГБ против отдельных инстансов.
3. **SSO на уровне gateway**: один oauth2-proxy в режиме forwardAuth, кука
   `*.domain`. Приложения не переписываются; позже заголовок/user можно прокинуть
   в ai-support вместо `DEMO_USER_ID` (RLS подхватит реальный user_id).
4. **Секреты** — per-project `.env` на сервере (chmod 600, не в git), у assistent-lite
   отдельный контур без токенов.
5. **Лимиты в compose**: `mem_limit`/`mem_reservation` на каждый сервис + якорь
   лог-ротации (`max-size: 10m, max-file: 3`) — чтобы один сервис не уронил хост.
6. **Swap 2 ГБ** как страховка, не как замена RAM.
7. Хост: UFW (только 22/80/443), fail2ban, unattended-upgrades, journald — лимит диска.

## 3. Сборка и деплой

- GitHub Actions в каждом репозитории собирает образ и пушит в GHCR
  (для private-репозиториев — тоже, сервер тянет с read-only токеном).
  На сервере образы **не собираются** (иначе всплески 1–2 ГБ при деплое).
- Деплой: `portal/deploy.sh <service>` — `docker compose pull`, `up -d`, healthcheck
  curl по внутреннему порту, откат — предыдущий тег образа.
- Теги образов: `sha-<short>` + `demo` (плавающий на последнюю успешную сборку).
- Демо-данные: сиды в compose при первом запуске (TaskManager `pnpm db:seed`,
  messenger `seed`-сервис уже есть, ai-support — миграции `db/migrate.py up`).
  Ночной reset демо-БД — скрипт по cron для публичных инстансов.

## 4. Наблюдаемость и бэкапы

- Обязательно: docker healthcheck'и у всех сервисов, `docker stats` в портал-README
  для рекрутера, алерт на `df -h > 85%` (cron + webhook в Telegram assistent'а).
- Фаза 2 (по желанию): Uptime Kuma (~150 МБ) или Prometheus+Grafana из DocMind.
- Бэкапы: ночной `pg_dump` общей PG + SQLite-файлы messenger/assistent-lite,
  ротация 7 дней, копия вне сервера (объектное хранилище/бекдоровый VPS).
  Восстановление проверяется вручную один раз.

## 5. Порядок работ (один вечер, агенты параллельно по репозиториям)

1. **Инфра (1 ч):** сервер, Docker, DNS `*.domain`, Traefik + ACME, oauth2-proxy
   с одним тестовым маршрутом, общий PostgreSQL, сети, якоря лимитов/логов.
2. **Волна 1 по compose (2 ч, агенты по проектам параллельно):** каждому проекту —
   правки только в compose/окружении: убрать host-порты, подключить к `edge`/`pg-net`,
   Traefik labels (поддомен + forwardAuth), healthcheck, demo-профиль без телефонии.
   Код приложений не трогаем.
3. **Шапка портала (0,5 ч):** лендинг со списком модулей, единый хедер-токены,
   ссылка на демо и на открытые репозитории.
4. **CI (0,5 ч):** GH Actions build+GHCR у всех модулей волны 1, deploy.sh,
   первый деплой с предсобранных образов.
5. **Проверка (0,5 ч):** чек-лист ниже, скриншоты, видео-прохождение 3–5 мин.

## 6. Критерии приёмки

- [ ] Каждый модуль открывается по поддомену, без логина — редирект на SSO.
- [ ] Прямой доступ по IP:порту приложений извне невозможен.
- [ ] `docker stats` в покое: суммарно ≤ 3,5 ГБ; ни один сервис не рестартит.
- [ ] Демо-логин работает на каждом модуле; данные сеются с нуля одной командой.
- [ ] Перезапуск сервера (`reboot`) поднимает всё само (`restart: unless-stopped`).
- [ ] Скриншоты и видео прохождения лежат в публичном README портала.

## 7. Риски и митигации

| Риск | Митигация |
|---|---|
| Сборка образов на сервере → OOM при живом демо | Только GHCR pull, на сервере нет билдов |
| assistent с реальными токенами в публичном доступе | Lite-режим: отдельная БД, нет бота/агентов, egress ограничен |
| ai-support Asterisk тянет ресурсы и UDP-порты | Profile `demo` без телефонии по умолчанию |
| Конфликт портов между compose-проектами | Host-порты убраны у всех; только Traefik публикуется |
| Диск забивают логи/образы | Лог-ротация в compose-якоре, weekly `image prune`, алерт 85% |
