# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased]

### Fixed

- Inbox (H2): гостевая тенантность в messenger-inbox (`owner_id` по `X-Auth-User-Id`
  с проверкой HMAC-подписи, ленивый demo-seed по гостю) и очистка гостевых данных
  inbox в `scripts/cleanup-guests.sh` перед удалением учёток в auth.
