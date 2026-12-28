# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased]

### Added

- Публичная страница статуса `/status` (агрегатор auth `/public-status`, внутренние
  health-чеки по edge-алиасам, ссылка в подвале), areyoubot добавлен в allowlist
  редиректов auth, миграции support переехали в образ (`backend/db` → `/db`).
- Приватная статистика владельца: страница `/stats` на portal за Traefik basic-auth
  (без ссылки с лендинга) — визиты лендинга (бикон в auth `/track` → `page_visits`),
  новые гости и расход LLM за сегодня (support `/internal/llm-usage`); доступ по
  `X-Stats-Token` из env. Свои лимиты видит и гость: срок песочницы в портал-баре
  (`/me.days_left`), ходы/токены за сегодня в чате support (`/api/v1/me/limits`).
- Реальный LLM для support реализован в ai-support-agent по `docs/llm-plan.md`:
  провайдер opencode CLI (паттерн Assistent), дневной бюджет токенов/ходов
  с откатом в mock, лимиты хода; в portal — env и volume `oc-home` в compose
  support, mem_limit backend 512m. Включение на сервере — после выкладки
  образа и кредов opencode.
- Этапы P0 1/3/5 плана доработок: лендинг приведён к факту (7 проектов,
  support — PUBLIC, crm/billing — закрытое демо без «бежевого»); Traefik-middleware
  `secheaders` на всех роутерах + `server_tokens off` в nginx; `/admin/cleanup`
  выведен из публичного роута auth + `hmac.compare_digest`; digest-пины
  traefik/postgres/areyoubot, пин GitHub Actions на SHA (приватные GHCR-образы
  модулей — остаток, нужен токен с `read:packages`). План реального LLM:
  `docs/llm-plan.md` (support первым, бюджет/лимиты до включения).
- Документы по итогам аудита готовности 2026-12-28: вердикт и оценка
  (`docs/readiness-audit-2026-12-28.md`) и план доработок по приоритетам
  P0–P3 (`docs/improvement-plan.md`, §0 — факты уже сделанной изоляции
  inbox и шаги деплоя).

### Fixed

- Inbox (H2): гостевая тенантность в messenger-inbox (`owner_id` по `X-Auth-User-Id`
  с проверкой HMAC-подписи, ленивый demo-seed по гостю) и очистка гостевых данных
  inbox в `scripts/cleanup-guests.sh` перед удалением учёток в auth.
