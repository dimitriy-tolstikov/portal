# Portal

Единый корпоративный портал-«витрина» из уже существующих пет-проектов:
общий лендинг и шапка, поддомены на каждый модуль, единая авторизация на уровне
gateway, сквозные сценарии между приложениями (задача из инбокса → TaskManager,
подсказка агента со ссылкой на документ базы знаний).

Статус: **минимальное ядро поднято** — лендинг (`site/`), Traefik с Let's Encrypt
и общий PostgreSQL 16 в `docker-compose.yml`; модули и SSO — по волнам из плана.
Подробный план: [docs/plan.md](docs/plan.md). Эксплуатация: [docs/runbook.md](docs/runbook.md).

## Модули

| Поддомен | Проект | Стек | Исходники |
|---|---|---|---|
| `portal.` | этот репозиторий (лендинг, Traefik, oauth2-proxy) | статика | открыто |
| `tasks.` | TaskManager | Next.js + Prisma + PostgreSQL | открыто |
| `support.` | ai-support-agent (текст; телефония — отдельный profile) | FastAPI + PostgreSQL (RLS) + SSE | закрыто, живое демо |
| `inbox.` | messenger-inbox-llm-demo | FastAPI + SQLite, LLM-подсказки | открыто |
| `warehouse.` | WarehouseSystem | .NET 9 + React + PostgreSQL | открыто |

Статика (`retail-network-sim`, `portfolio`, `smart-logistic-auctions`) живёт на
GitHub Pages и на сервер не ставится. Волна 2: `task-api-test`, assistent-lite
(только Control UI с демо-БД). Волна 3: DocMind на облачных LLM,
`microservices` on-demand.

Политика исходников: код, написанный для заказчика, принадлежит заказчику по
договору. Закрыты только собственные продуктовые наработки автора; они подняты
как демо, архитектура обсуждается на интервью, стиль кода виден в открытых репозиториях.

## Сервер

- **4 vCPU / 8 ГБ RAM / 80 ГБ NVMe**, Ubuntu 24.04 + Docker, swap 2 ГБ.
- Только Traefik публикует 80/443 (Let's Encrypt); порты приложений наружу закрыты.
- Один общий PostgreSQL 16 (отдельные БД/юзеры), образы — из GHCR (сборка в GitHub Actions).
- SSO — oauth2-proxy в режиме forwardAuth, сессионная кука на `*.domain`.

Оценка idle-памяти ядра — ~2,5 ГБ из 8 ГБ; детали и лимиты — в [docs/plan.md](docs/plan.md).

## Быстрый старт

Локально и на сервере одинаково (нужен только Docker):

```bash
cp .env.example .env   # DOMAIN, ACME_EMAIL, POSTGRES_PASSWORD; chmod 600 .env
./scripts/deploy.sh    # pull образов, up, healthcheck лендинга
# открыто: https://portal.<DOMAIN>/  (на локальной проверке без домена — см. docs/runbook.md)
```

## Деплой на сервер

Минимальный вариант — **git pull + compose на сервере**, без сборки образов на хосте:
образы `traefik`/`nginx`/`postgres` публичные, лендинг — статика из репозитория.

1. Сервер: Ubuntu 24.04, Docker, UFW только 22/80/443 (команды — в [docs/runbook.md](docs/runbook.md)).
2. DNS: `portal.<domain>` (позже `*.domain`) → IP сервера.
3. `git clone <repo> portal && cd portal`, заполнить `.env`, `./scripts/deploy.sh`.
4. Обновление: `git pull && ./scripts/deploy.sh`.

## Следующие шаги

1. Купить/выбрать домен, завести DNS `*.domain` → сервер.
2. Поднять инфраструктуру по [docs/plan.md](docs/plan.md): Traefik + oauth2-proxy + общий PostgreSQL.
3. Подключить модули волны 1 правками только compose/окружения (код не трогаем).
4. GH Actions → GHCR для каждого модуля, первый деплой, скриншоты и видео-прохождение.
