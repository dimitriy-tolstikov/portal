# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased]

### Added

- Документы по итогам аудита готовности 2026-12-28: вердикт и оценка
  (`docs/readiness-audit-2026-12-28.md`) и план доработок по приоритетам
  P0–P3 (`docs/improvement-plan.md`, §0 — факты уже сделанной изоляции
  inbox и шаги деплоя).

### Fixed

- Inbox (H2): гостевая тенантность в messenger-inbox (`owner_id` по `X-Auth-User-Id`
  с проверкой HMAC-подписи, ленивый demo-seed по гостю) и очистка гостевых данных
  inbox в `scripts/cleanup-guests.sh` перед удалением учёток в auth.
