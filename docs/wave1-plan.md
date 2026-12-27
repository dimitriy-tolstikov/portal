# План волны 1: полная загрузка портала (5 сервисов)

Сервер: `tolstik.dev` (46.8.19.139, Ubuntu 26.04, Docker 29, Compose v2.40).
Сеть: wildcard `*.tolstik.dev` → сервер; наружу только Traefik 80/443; порты приложений не публикуются.
Ядро уже поднято: Traefik (ACME/Let's Encrypt, CLI-конфиг), лендинг, общий PostgreSQL 16 (`pg-net`, internal).

## Состав волны 1

| # | Поддомен | Модуль | Источник на диске | Стек |
|---|---|---|---|---|
| 1 | `portal.` | Лендинг | этот репозиторий, `site/` | статика в nginx |
| 2 | `tasks.` | TaskManager | `products/TaskManager` | Next.js + Prisma + worker + PG |
| 3 | `support.` | ai-support-agent (текст, без телефонии) | `clients/ai-support-agent` | FastAPI + PG (RLS) + SSE, фронт — прод-сборка |
| 4 | `inbox.` | messenger-inbox-llm-demo | `products/Assistent/showcase/messenger-inbox-llm-demo` | FastAPI + worker + SQLite |
| 5 | `warehouse.` | WarehouseSystem | `products/WarehouseSystem` | .NET 9 backend + React frontend + PG |

## Общие принципы интеграции

1. Каждый модуль — отдельный compose-проект в `/opt/<module>` на сервере
   (исходники rsync'ом с локальной машины, адаптированный compose хранится в этом репозитории: `modules/<name>/docker-compose.yml`).
2. Сети `portal_edge` и `portal_pg-net` — `external: true`, создаются ядром; сервисы модулей к ним подключаются, host-порты убраны.
3. Traefik labels: `Host(<sub>.tolstik.dev)`, entrypoints `websecure`, `tls.certresolver=letsencrypt`, forwardAuth — после SSO.
4. Один PostgreSQL: отдельные БД и пользователи на модуль (`taskmanager`, `aisupport`, `warehouse`),
   создаются init-скриптом ядра при первом старте; пароли — только в серверных `.env` (chmod 600), не в git.
5. Секреты всех модулей генерируются на сервере (`openssl rand`), дефолты из репозиториев не используются.
6. Сборка образов — на сервере по одному модулю за раз с контролем свободной RAM (7,7 ГБ), `mem_limit` на каждый сервис.
7. После каждого модуля: `curl https://<sub>.tolstik.dev/healthz` (или профильный health-эндпоинт) + проверка главной страницы.

## SSO (oauth2-proxy)

- Блокер: нужен OAuth-провайдер и client_id/secret (GitHub/Google) — вводит владелец.
- До SSO модули без собственной авторизации (support, inbox) закрываются Traefik basic-auth либо не публикуются до SSO.
- После получения кред: oauth2-proxy в режиме forwardAuth, кука на `.tolstik.dev`, middleware на роутерах модулей (лендинг — публичный).

## По модулям

### support. (инвентаризация готова)

- Сервисы демо: `db` не нужен — общий PG, БД `aisupport`; `migrate` one-shot (`python /db/migrate.py up`, сид внутри миграций 0001–0004); `backend` FastAPI :8000, health `GET /healthz`; `frontend` — пересобрать из Vite dev в прод-статику (multi-stage → nginx со сплитом `/api` → backend).
- Телефония (`asterisk`, `telephony`) исключена из compose волны 1 полностью.
- Env: `POSTGRES_APP_PASSWORD`, `WEBHOOK_SECRET` (сгенерировать), `DEMO_USER_ID=00000000-...-0001` (как в сиде), `LLM_PROVIDER=mock` (ключ не требуется; реальный LLM — позже по ключу владельца).
- SSE: 1 реплика backend (in-memory шина), Traefik без буферизации, длинные таймауты.
- Авторизации в приложении нет → до SSO только basic-auth на Traefik.

### inbox. (инвентаризация готова)

- Сервисы: `seed` one-shot (`python -m inbox_demo.seed`), `api` (uvicorn :8080, health `GET /health` — заодно проверка БД), `worker` (poll 3 c). Один образ, сборка лёгкая (4 зависимости).
- Storage: SQLite `/data/inbox.db` в именованном volume, общий для seed/api/worker (без WAL — демо-масштаб, 1 реплика).
- Env/секреты (сгенерировать на сервере): `HOOK_TOKEN`, `INBOX_UI_TOKEN` (в их compose даже не прокинут, дефолт `dev-secret`); `LLM_PROVIDER` в mock при пустом ключе — демо работает без ключа.
- UI: в образ не попадает `ui/dist` — монтируем готовый `ui/dist` в `/app/ui/dist:ro` при деплое; живой сценарий волны 1 — легаси `/demo`.
- Авторизации пользователей нет, легаси-API открыт → до SSO только Traefik basic-auth.
- `harness_worker` (opencode CLI) в compose не входит — Control-UI чат мёртв, не блокер для демо инбокса.

### tasks. (TaskManager)

- Сервисы: `app` Next.js standalone :3000 (health `GET /api/health`, проверка БД), `worker` (tsx, поллинг 60 c, без порта).
- Миграции — автоматически в entrypoint (`prisma migrate deploy`). Сид в прод-образе не запускается (нет tsx/lib) —
  демо-аккаунт создаётся регистрацией через API/UI после старта; готовый сид — только с локальной машины при открытом доступе к БД.
- Env: `DATABASE_URL` на общую PG (БД `taskmanager`), `SESSION_SECRET` (сгенерировать), `VAPID_*` опционально (пуш).
- Своя авторизация (email+пароль, сессия в httpOnly-куке) — за Traefik HTTPS работает как есть. `NEXT_PUBLIC_*` нет, билд без env.
- Сборка самая тяжёлая в волне (Next 16 build) — деплоится последним, с контролем RAM.

### warehouse. (WarehouseSystem)

- Сервисы: `frontend` nginx :80 (Traefik → сюда, `/api/` проксируется в backend), `backend` .NET 9 :8080 без host-порта.
- Миграции EF Core и сид админа (`admin` / `ADMIN_PASSWORD`) — автоматически при первом старте, БД должна существовать заранее (создаём на общей PG).
- Env: connection string на общую PG, `Jwt__Key` (≥32 символа, сгенерировать), `ADMIN_PASSWORD` (сгенерировать, один раз).
- Блокер: `UseHttpsRedirection` без ForwardedHeaders за прокси — минимальный патч `Program.cs` (ForwardedHeaders перед HTTPS-редиректом).
- Health: backend `GET /health`; фронту добавляем healthcheck `wget /`.

## Дизайн лендинга (редизайн)

- Тёмная тема, hero с CTA, карточки модулей со статусами (`доступен`/`подключается`, переключается в `site/app.js`), блок архитектуры «Интернет → Traefik → модули → PG», доступность: skip-link, видимый фокус, `prefers-reduced-motion`, адаптив до мобильных.
- Поддомены в карточках собираются от текущего хоста автоматически.

## Проверка в конце

- [x] `docker ps` на сервере: все сервисы up/healthy (tasks-worker пересобран с `lib/`+`tsconfig.json`, волны тикают)
- [x] `docker stats`: суммарный idle ≈ 0,36 ГБ при лимитах сервисов (≤ 3,5 ГБ по плану)
- [x] Каждый поддомен открывается по HTTPS, сертификаты Let's Encrypt валидны
- [x] Демо-логин/данные работают в каждом модуле (warehouse: admin+JWT; tasks: demo@; support: сид-диалог; inbox: очередь done)
- [x] `https://portal.tolstik.dev` — новый дизайн, карточки ведут на живые модули
- [x] Известные косяки перечислены ниже с пометкой «исправлено/осталось»

## Найденные косяки

Исправлено при деплое:

1. **TaskManager app-образ**: entrypoint `npx prisma` не работает в runner (pnpm: нет `.bin`, `@prisma/engines` и др. только в сторе). Обход: миграции one-shot сервисом из worker-образа, app стартует `node server.js`; в их Dockerfile добавлены staging-копии `@prisma/*` из стора (полностью проблему CLI в app не решает — нужен COPY всего стора или `pnpm deploy`).
2. **TaskManager worker-образ**: не копировались `lib/` и `tsconfig.json` (импорты `@/lib/*`) — воркер падал с MODULE_NOT_FOUND. Добавлено в их `worker/Dockerfile`.
3. **TaskManager app**: standalone Next биндится на IP контейнера (HOSTNAME из Docker) — healthcheck на 127.0.0.1 не проходил. Фикс: `HOSTNAME=0.0.0.0`.
4. **Warehouse**: `UseHttpsRedirection` без ForwardedHeaders за прокси уводил на `:8080`. Добавлен `UseForwardedHeaders` (KnownNetworks пуст — доверяем только docker-прокси по факту сети).
5. **ai-support**: миграция `0003_rls` жёстко ссылается на БД `ai_support` — общая БД названа так же. Телефония исключена из compose, фронт пересобран в прод-статику (был Vite dev-server).
6. **messenger-inbox**: `INBOX_UI_TOKEN` не прокинут в их compose (дефолт `dev-secret`) — задаём сгенерированный; UI-splat монтируется готовым `ui/dist`.
7. **Traefik**: с файлом статик-конфига CLI-флаги резолверов игнорируются — вся статика переведена в CLI (см. ядро).

Осталось / требует владельца:

8. **SSO отсутствует**: oauth2-proxy требует OAuth-кред (client_id/secret GitHub/Google). До SSO support/inbox закрыты Traefik basic-auth (пароль — `/opt/portal/deploy/basicauth/password.txt` на сервере); tasks/warehouse — со своей авторизацией.
9. **Демо-креды слабые и известные**: tasks `demo@example.com/demo12345` (публичный модуль, своя авторизация) — сменить/удалить перед публичным показом; warehouse admin-пароль сгенерирован и лежит только на сервере (`/opt/warehouse/ADMIN_PASSWORD.txt`).
10. **Корень `tolstik.dev`** — решено владельцем 2026-12-27: отдельного лендинга на корне нет (витрина одна, на `portal.`), apex и `www.` редиректятся на неё 308-й через Traefik `apexredirect` (regex-middleware в лейблах portal-сервиса, путь и query сохраняются).
11. **inbox**: легаси-API без авторизации за basic-auth — ок для демо; SQLite без WAL (ошибка `database is locked` под нагрузкой), harness_worker/opencode не входит.
12. **support**: нет пользовательской авторизации (фиксированный DEMO_USER_ID), LLM в mock; реальный LLM — по ключу владельца.
13. **TaskManager seed** не запускается в прод-образе (нет tsx/lib в runner) — демо-аккаунт создан регистрацией через API, без сид-контента.

## Патчи волны 1.5 (CRM/billing гейт оплаты)

Добавлено при реализации `docs/plan.md` §1 волна 1.5 / §5 шаг 5.5 (реестр патчей, как выше):

14. **WarehouseSystem**: `ShipmentEntity.CrmClientId`/`InvoiceId` (+миграция EF `AddShipmentBillingFields`), проброс в `ShipmentEditDto`, серверный гейт approve в `ShipmentService.ChangeStateAsync` через `IBillingGate` (синхронный GET статуса счёта в billing, `X-Service-Token`, fail-closed; пустой `InvoiceId` — legacy без гейта). Фронт поля не показывает — задаются через API.
15. **TaskManager**: `Task.invoiceId` (+миграция prisma), `lib/billingGate.ts` (`assertTaskPayable`, fail-closed: нет токена/ошибка сети/не `paid` → отказ), гейт во всех путях перевода в DONE (update/create/bulk/recurrence; toggle и MCP идут через сервис). Фронт поле не показывает — задаётся через API/MCP.
16. **Новые модули** — отдельные репозитории `products/CrmSystem` и `products/BillingSystem` (в портале только compose-адаптации `modules/crm`, `modules/billing`); FastAPI server-rendered, свои БД `crm`/`billing` в общем PG, провижининг — `scripts/provision-wave15.sh`; billing отдаёт сервисный `GET /api/invoices/{id}/status` по `X-Service-Token`.
17. **Picker-интеграции (выбор внешних объектов из списка, а не ручной ID)** — каждый модуль отдаёт `GET …/picker?q=&status=&limit=&offset=` → `{items:[{id,label,sublabel,status}],total}` по `X-Service-Token` (общий intra-portal токен = существующий `BILLING_SERVICE_TOKEN`, новых секретов нет): billing — `/api/service/invoices/picker`, crm — `/api/clients/picker` (гостевая подпись или токен), tasks — `/api/service/tasks/picker`, warehouse — `/api/service/shipments/picker`. Потребители: billing-форма (select клиента из CRM, select объекта tasks/warehouse), CRM-форма ссылки (select по source), TaskManager (proxy `/api/integrations/billing-invoices` + select в форме задачи), Warehouse (proxy `/api/integrations/{crm-clients,billing-invoices}` + select'ы `crmClientId`/`invoiceId` в форме отгрузки). Compose: internal URL по edge-алиасам `crm:8000`/`billing:8000`/`tasks-app:3000`/`warehouse-backend:8080`. Фикс по факту прода: роут Warehouse-API для UI — без префикса `api/` (frontend-nginx срезает его).
18. **Сквозной smoke-чек на сервере**: гость → клиент в CRM → select в billing-форме → счёт на существующую задачу → mock-оплата (`paid` виден гейт-эндпоинту) → тот же счёт/клиент видны в proxy-select'ах TaskManager и Warehouse; picker без токена → 401.
