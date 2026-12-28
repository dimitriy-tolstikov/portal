# Portal

[![Docker](https://github.com/dimitriy-tolstikov/portal/actions/workflows/docker.yml/badge.svg)](https://github.com/dimitriy-tolstikov/portal/actions/workflows/docker.yml)

Единый корпоративный портал-«витрина» из уже существующих пет-проектов:
общий лендинг и шапка, поддомены на каждый модуль, единая авторизация на уровне
gateway, сквозные сценарии между приложениями (задача из инбокса → TaskManager,
подсказка агента со ссылкой на документ базы знаний).

Статус: **все модули волны 1 уже развёрнуты на tolstik.dev** — лендинг (`site/`), Traefik с Let's Encrypt,
общий PostgreSQL 16, гостевая SSO (`modules/auth`) и сервисы задач, поддержки,
инбокса и склада (`portal.`/`auth.`/`tasks.`/`support.`/`inbox.`/`warehouse.`,
см. [docs/wave1-plan.md](docs/wave1-plan.md)). Подробный план: [docs/plan.md](docs/plan.md).
Эксплуатация: [docs/runbook.md](docs/runbook.md).

SSO — гостевая авторизация `modules/auth`: анонимный гость в один клик (forwardAuth
`/authz`, сессионная кука на `.tolstik.dev`), без внешнего OAuth-провайдера;
oauth2-proxy не используется (решение владельца в [docs/plan.md](docs/plan.md)).

## Модули

Видимость репозиториев — по факту на GitHub (`gh repo view`), на дату правки README.

| Поддомен | Проект | Стек | Репозиторий |
|---|---|---|---|
| `portal.` | этот репозиторий (лендинг, Traefik, гостевая SSO `modules/auth`) | статика | открыто (PUBLIC) |
| `auth.` | гостевая SSO портала (`modules/auth` в этом репозитории) | FastAPI + PostgreSQL (`portal_auth`) | открыто (PUBLIC, этот репозиторий) |
| `tasks.` | TaskManager | Next.js + Prisma + PostgreSQL | открыто (PUBLIC) |
| `support.` | ai-support-agent (текст; телефония — отдельный profile) | FastAPI + PostgreSQL (RLS) + SSE | открыто (PUBLIC) |
| `inbox.` | messenger-inbox-llm-demo | FastAPI + SQLite, LLM-подсказки, изоляция по гостю | открыто (PUBLIC) |
| `warehouse.` | WarehouseSystem | .NET 9 + React + PostgreSQL | открыто (PUBLIC) |
| `crm.` | CrmSystem (CRM-lite) — карточка клиента (волна 1.5) | FastAPI + PostgreSQL | закрыто (PRIVATE) |
| `billing.` | BillingSystem (Billing-lite) — счета и mock-оплата, гейт `paid` для warehouse/tasks (волна 1.5) | FastAPI + PostgreSQL | закрыто (PRIVATE) |
| `areyoubot.` | AreYouBot — детектор «бот или человек» по 40 браузерным сигналам, вердикт без хранения данных | FastAPI + JavaScript | открыто (PUBLIC) |

Прочие проекты автора, не входящие в волну 1:

| Проект | Репозиторий |
|---|---|
| Assistent | закрыто (PRIVATE) |
| DocMind | закрыто (PRIVATE) |
| portfolio-source | закрыто (PRIVATE) |
| smart-logistic-auctions | закрыто (PRIVATE) |
| microservices | открыто (PUBLIC) |

Статика (`retail-network-sim`, `portfolio`, `smart-logistic-auctions`) живёт на
GitHub Pages и на сервер не ставится. Волна 2: `task-api-test`, assistent-lite
(только Control UI с демо-БД). Волна 3: DocMind на облачных LLM,
`microservices` on-demand.

Политика исходников: код, написанный для заказчика, принадлежит заказчику по
договору. Закрыты (PRIVATE) только собственные продуктовые наработки автора —
для них поднято только живое демо без публичных исходников; архитектура обсуждается
на интервью, стиль кода виден в открытых репозиториях. Все модули волны 1 выше —
открыты (PUBLIC), включая ai-support-agent.

## Сервер

- **4 vCPU / 8 ГБ RAM / 80 ГБ NVMe**, Ubuntu 24.04 + Docker, swap 2 ГБ.
- Только Traefik публикует 80/443 (Let's Encrypt); порты приложений наружу закрыты.
- Один общий PostgreSQL 16 (отдельные БД/юзеры), образы — из GHCR (сборка в GitHub Actions).
- SSO — гостевая `modules/auth` в режиме forwardAuth (`/authz`), сессионная кука на `.domain`; oauth2-proxy не используется.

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

1. GHCR-миграция модулей волны 1 по одному: GitHub Actions → образ → compose на `image: ghcr.io/...` → деплой pull'ом (см. [docs/plan.md](docs/plan.md), §3, шаг 5); до миграции модуль помечается как «build на сервере (миграция идёт)».
2. Инфра-доводка: Traefik-роутер на warehouse (forwardAuth), редирект корня домена на `portal.`.
3. Волна 1.5+: support читает `X-Auth-User-Id` вместо фиксированного `DEMO_USER_ID`; CRM-lite (карточка клиента) и billing-lite (mock-оплата) замыкают бизнес-цепочку — см. [docs/plan.md](docs/plan.md) §1; реальный LLM в демо — отдельной задачей после основного функционала (до неё — mock).
4. Скриншоты и видео-прохождение, приёмка по [docs/plan.md](docs/plan.md) §6.
