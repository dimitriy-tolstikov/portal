# Runbook портала

Краткая эксплуатация. Архитектура, состав модулей и лимиты — в [plan.md](plan.md).

## Первый деплой на чистый сервер (Ubuntu 24.04)

Полный развёртывание одной командой — `scripts/bootstrap.sh`: хост (docker/ufw,
если нет), генерация всех секретов в корневой `.env` и `modules/<m>/.env`
(идемпотентно, существующие не перегенерируются), ядро, провижининг БД всех
волн, деплой модулей из GHCR, seed, smoke поддоменов. Предусловия: DNS
`*.​<DOMAIN>` на этот сервер (ACME по HTTP-01), GHCR PAT (read:packages) в
`GHCR_TOKEN`, для support — каталог миграций `db/` из ai-support-agent
(`SUPPORT_DB_DIR=...`, без него support пропускается с предупреждением).
Скрипт рассчитан на тот же домен `tolstik.dev`; на новом домене сначала
параметризовать `COOKIE_DOMAIN`/email в `modules/auth`.

```bash
git clone <repo-url> portal && cd portal
sudo DOMAIN=tolstik.dev ACME_EMAIL=admin@tolstik.dev GHCR_TOKEN=ghp_xxx \
  ./scripts/bootstrap.sh
# SKIP_HOST=1 — без установки docker/ufw; SKIP_SEED=1 — без демо-данных;
# BOOTSTRAP_DRY_RUN=1 — только генерация env и план, без docker
```

Ручной вариант коротко — Docker + фаервол (наружу только SSH и Traefik
80/443), `cp .env.example .env && chmod 600 .env`, `./scripts/deploy.sh`;
но провижининг БД волны 1, env модулей и миграции support при этом
придётся делать вручную, поэтому предпочтителен bootstrap.

DNS на сервере нужен заранее: `portal.<DOMAIN>` (ACME ходит по HTTP-01 на порт 80).
Локальная проверка без домена: в `.env` любой `DOMAIN`, затем
`curl -k --resolve portal.<DOMAIN>:443:127.0.0.1 https://portal.<DOMAIN>/healthz` —
сертификат самоподписный временный, лендинг должен ответить `ok`.

## GHCR-пакеты: только приватные

Все пакеты `ghcr.io/dimitriy-tolstikov/*` (portal, portal-auth, taskmanager-app/worker,
warehouse-backend/frontend, ai-support-backend/frontend, assistent-inbox,
crm-system, billing-system) — **private**.
Код репозиториев при этом публичный, это нормально: видимость пакета и репозитория независимы.

Правила:

1. Публичный пакет обратно приватным не сделать (one-way door в GitHub). Поэтому новый пакет
   после первой публикации проверить: Package settings → видна ли настройка приватности.
   Если пакет случайно стал публичным — удалить пакет (Danger Zone) и пересоздать,
   перезапустив workflow; публичным не оставлять.
2. Workflow пушат образы штатным `GITHUB_TOKEN` (permissions `packages: write` в workflow);
   видимость пакетов workflow не меняет.
3. Сервер тянет образы только после `docker login ghcr.io`: classic PAT со scope
   `read:packages` от аккаунта-владельца, конфиг — `/root/.docker/config.json` (chmod 600).
   PAT в git и в чаты не класть; ротация — раз в год или при подозрении на утечку
   (создать новый, перелогиниться, старый отозвать).

## Портал-бар в модулях

В каждый модуль встроена общая шапка: кнопка «← Портал», меню быстрого перехода
на все модули, текущий пользователь и экран загрузки при переходах между поддоменами.
Реализация одна — `site/portal-bar.js` в образе портала; модуль подключает её одной
строкой в главный HTML/лейаут:

```html
<script src="https://portal.tolstik.dev/portal-bar.js" data-portal-bar defer></script>
```

Нюанс по фреймворкам: бар инициализируется только после `window load` и ставит
watchdog на самовосстановление узлов. Для Next.js tasks статичный скрипт в `<head>`
вызывал hydration mismatch (#418) — React сносил узлы бара; там бар грузит клиентский
`PortalBarLoader` (useEffect после маунта). В новый React/Next-модуль — тот же приём,
не тег в head.

- `data-user-mode="owner"` — для owner-only сервисов (warehouse): статичная
  подпись «Владелец» вместо гостя (inbox с 2026-12-28 — в гостевом режиме, как
  остальные модули). По умолчанию (`guest`) бар тянет имя из
  `GET https://auth.tolstik.dev/me` (кука `.tolstik.dev`, CORS только для своих поддоменов).
- Бар сам ставит `padding-top:44px` на `<html>`; приложениям с лейаутом на 100vh
  нужна точечная компенсация (пример — inbox: `html.portal-bar-on .layout{height:calc(100dvh - 44px)}`).
- Ссылки на соседние поддомены бар перехватывает сам: сразу экран загрузки
  + флаг в sessionStorage для целевого модуля. Карточки лендинга помечены `data-portal-nav`.
- Версионировать `?v=` не нужно: nginx отдаёт `portal-bar.js` с коротким
  `Cache-Control: max-age=300`, дальше браузер ревалидирует по ETag (матчинг по пути
  без query, поэтому и старый тег с `?v=` получит актуальный файл). Новый модуль
  без подключения бара в прод не выводить.

## Деплой модуля

```bash
./scripts/deploy.sh <service>   # pull из GHCR, up -d, healthcheck; откат — предыдущий тег
```

На сервере образы не собираются (билды — GitHub Actions → GHCR).

**Чек-лист перед деплоем (бесшовность — задача в `docs/improvement-plan.md` §0):**

> При следующей задаче по portal: напомнить владельцу про незакрытый
> бесшовный откат (см. верх `docs/improvement-plan.md`).

1. Серверный каталог свежий: `/opt/portal` — git, `git pull --ff-only`,
   дерево чистое. Снимок без git — источник инцидента 2027-01-01
   (старый compose без `STATS_TOKEN` → новый контейнер падал, лендинг лежал).
2. Preflight: `docker compose config -q` актуальным compose; все
   `${VAR}`, нужные образу (шаблон nginx: `STATS_TOKEN`), присутствуют в env.
3. Новый образ сначала пробным контейнером на запасном порту →
   `/healthz` и `/` зелёные; только потом переключение на боевом имени.
4. Сразу после: smoke снаружи (healthz, `/`, ключевые концы сервиса).
   Провал → `./scripts/deploy.sh rollback <service>` (предыдущий образ
   сохранён в `deploy/state/<service>.prev` до обновления).

## Проверка здоровья

```bash
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
docker stats --no-stream
curl -fs https://tasks.<domain>/api/health
df -h /   # алерт при > 85%
```

## Доступ по SSH

Только `root@tolstik.dev` (ключ `~/.ssh/portfolio_actions_deploy`). Других
пользователей не пробовать: неудачные входы ведут к бану IP (fail2ban) —
порт 22 начинает отклонять подключения (connection refused) даже для root.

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

## Волна 1.5: CRM и billing

Деплой новых модулей (после GHCR-образов и провижининга БД):

```bash
# 1) секреты в /opt/crm/.env и /opt/billing/.env (CRM_DB_PASSWORD, BILLING_DB_PASSWORD,
#    BILLING_SERVICE_TOKEN — один и тот же токен также в env warehouse/tasks)
# 2) роли и БД crm/billing на общей PG:
./scripts/provision-wave15.sh
# 3) деплой модулей (pull из GHCR, предыдущий образ сохраняется для отката):
./scripts/deploy.sh crm billing
# 4) откат при необходимости:
./scripts/deploy.sh rollback crm   # или billing
# 5) сиды: ./scripts/seed-demo.sh crm billing
```

- Гейт оплаты: warehouse не апрувит Shipment и tasks не закрывает задачу в DONE,
  если у документа указан `invoice_id` счёта billing со статусом не `paid`
  (billing недоступен — тоже отказ, fail-closed). Документ без `invoice_id` гейтом не затрагивается.
- Бэкап: БД `crm` и `billing` включаются в общий `pg_dump` как остальные; после восстановления
  проверить ссылочную целостность CRM (таблица ссылок по ID).
- Ночной reset и `cleanup-guests.sh` охватывают `crm`/`billing` (гостевые данные по `guest_id`).

## Приватная статистика (/stats)

Страница владельца на `https://portal.<domain>/stats` (с лендинга не линкуется), закрыта
Traefik basic-auth (`demoauth`, роутер `portal-stats`, приоритет 100) + токеном `X-Stats-Token`
для внутренних прокси. Данные: визиты лендинга (бикон `site/app.js` → `POST auth/track` →
таблица `page_visits`, чистка >90 дней в cleanup-guests), новые гости (auth-БД) и расход LLM
сегодня (support `GET /internal/llm-usage`, in-process счётчик — сбрасывается при рестарте бэкенда).

Включение на сервере:

```bash
# 1) basic-auth пользователи (файл не в git, права 600):
htpasswd -nbB owner 'ВЫБРАТЬ_ПАРОЛЬ' >> deploy/basicauth/users   # или BCrypt из любого генератора; строки: login:hash
chmod 600 deploy/basicauth/users
# 2) один случайный токен в трёх .env (корень — STATS_TOKEN, /opt/auth — STATS_TOKEN, /opt/support — LLM_STATS_TOKEN)
# 3) деплой ядра и модулей: ./scripts/deploy.sh (portal), ./scripts/deploy.sh auth support
```

Гость видит свои лимиты сам: портал-бар показывает остаток дней песочницы (`/me`: `days_left`),
чат support — свои ходы/токены за сегодня (`GET /api/v1/me/limits`).
Публичная версия без секретов — `/status` на лендинге (агрегатор auth `/public-status`):
внутренние health-чеки модулей по edge-алиасам, кэш 30 с; ссылка — в подвале лендинга.

## Частые проблемы

| Симптом | Что смотреть |
|---|---|
| Модуль отдаёт 502 | `docker logs <service>`, healthcheck, не поднялся ли после OOM (`dmesg \| grep -i oom`) |
| Диск забит | `docker system df`, логи (`log max-size 10m × 3` уже в compose), `image prune` |
| Не пускает SSO | логи auth (`docker logs auth-auth`), кука на `.domain`, срок сессии; oauth2-proxy не используется (гостевая SSO) |
| Медленный деплой/билд | Сборка случайно идёт на сервере — образы только из GHCR |
