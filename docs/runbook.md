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

- `data-user-mode="owner"` — для owner-only сервисов (warehouse, inbox): статичная
  подпись «Владелец» вместо гостя. По умолчанию (`guest`) бар тянет имя из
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

## Частые проблемы

| Симптом | Что смотреть |
|---|---|
| Модуль отдаёт 502 | `docker logs <service>`, healthcheck, не поднялся ли после OOM (`dmesg \| grep -i oom`) |
| Диск забит | `docker system df`, логи (`log max-size 10m × 3` уже в compose), `image prune` |
| Не пускает SSO | логи auth (`docker logs auth-auth`), кука на `.domain`, срок сессии; oauth2-proxy не используется (гостевая SSO) |
| Медленный деплой/билд | Сборка случайно идёт на сервере — образы только из GHCR |
