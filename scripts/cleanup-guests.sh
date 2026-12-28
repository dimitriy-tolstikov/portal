#!/usr/bin/env bash
# Чистка гостевых песочниц старше TTL (дней из $1, по умолчанию 7) без активности.
# Порядок важен: сначала данные модулей (support — по user_id, tasks — по email гостя),
# потом учётки в portal_auth через /admin/cleanup. Запускать по cron на сервере (root):
#   30 4 * * * /opt/portal/scripts/cleanup-guests.sh >> /var/log/portal-cleanup.log 2>&1
set -euo pipefail
TTL_DAYS="${1:-7}"
case "$TTL_DAYS" in (*[!0-9]*|"") echo "TTL должен быть числом дней: $TTL_DAYS" >&2; exit 1;; esac

guest_ids=$(docker exec portal-postgres-1 psql -U portal -d portal_auth -At -c \
  "SELECT id FROM guest_users WHERE last_seen < now() - ('$TTL_DAYS days')::interval;")

if [ -z "${guest_ids// }" ]; then
  echo "$(date -Is) guests to clean: 0"
  exit 0
fi

# support: строки гостя в ai_support (RLS выключен для суперюзера portal — psql идёт напрямую)
for id in $guest_ids; do
  docker exec portal-postgres-1 psql -U portal -d ai_support -v ON_ERROR_STOP=1 <<SQL
DELETE FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = '$id');
DELETE FROM conversation_events WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id = '$id');
DELETE FROM conversations WHERE user_id = '$id';
DELETE FROM support_tickets WHERE user_id = '$id';
DELETE FROM orders WHERE user_id = '$id';
SQL
done

# tasks: гость = User с email *@guest.tolstik.dev и без активности в sec-системе нет —
# удаляем по списку id из auth (email guest-<id8>@guest.tolstik.dev собирается из uuid)
for id in $guest_ids; do
  short=$(echo "$id" | tr -d '-' | cut -c1-8)
  docker exec portal-postgres-1 psql -U portal -d taskmanager -v ON_ERROR_STOP=1 \
    -c "DELETE FROM \"User\" WHERE email = 'guest-$short@guest.tolstik.dev';"
done

# crm/billing (волна 1.5): данные гостя по guest_id (links чистятся каскадом с clients)
for id in $guest_ids; do
  docker exec portal-postgres-1 psql -U portal -d crm -v ON_ERROR_STOP=1 \
    -c "DELETE FROM clients WHERE guest_id = '$id';"
  docker exec portal-postgres-1 psql -U portal -d billing -v ON_ERROR_STOP=1 \
    -c "DELETE FROM invoices WHERE guest_id = '$id';"
done

# warehouse: гость = локальный User с ExternalId (uuid гостя), склад — по владельцу.
# Порядок по FK: строки документов/балансов -> документы -> справочники -> склады -> пользователь.
for id in $guest_ids; do
  docker exec portal-postgres-1 psql -U portal -d warehouse -v ON_ERROR_STOP=1 <<SQL
DELETE FROM "ShipmentItems" WHERE "ShipmentId" IN (SELECT "Id" FROM "Shipments" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id')));
DELETE FROM "IncomeItems" WHERE "IncomeId" IN (SELECT "Id" FROM "Incomes" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id')));
DELETE FROM "Balances" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Shipments" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Incomes" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Clients" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Resources" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Units" WHERE "WarehouseId" IN (SELECT "Id" FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id'));
DELETE FROM "Warehouses" WHERE "OwnerUserId" IN (SELECT "Id" FROM "Users" WHERE "ExternalId" = '$id');
DELETE FROM "Users" WHERE "ExternalId" = '$id';
SQL
done

# inbox (messenger-inbox, SQLite /data/inbox.db): тенантность по owner_id (uuid гостя,
# conversations.owner_id; messages/message_queue/suggestions — через conversations).
# Контейнер резолвится динамически, как auth; отсутствие inbox не валит чистку остальных модулей.
INBOX_CT=$(docker ps --filter name=inbox-api --format '{{.Names}}' | head -1)
if [ -n "$INBOX_CT" ]; then
  for id in $guest_ids; do
    echo "$(date -Is) inbox: cleaning guest $id"
    if ! docker exec "$INBOX_CT" python3 - "$id" <<'PY'
import sqlite3, sys
owner = sys.argv[1]
# Файл БД общий с работающими api/worker: ждём освобождения вместо немедленной ошибки.
con = sqlite3.connect("/data/inbox.db", timeout=30)
cur = con.cursor()
cur.execute("PRAGMA busy_timeout = 30000")
conv = "SELECT id FROM conversations WHERE owner_id = ?"
cur.execute(f"DELETE FROM suggestions WHERE conversation_id IN ({conv})", (owner,))
cur.execute(f"DELETE FROM message_queue WHERE conversation_id IN ({conv})", (owner,))
cur.execute(f"DELETE FROM messages WHERE conversation_id IN ({conv})", (owner,))
cur.execute("DELETE FROM chat_messages WHERE owner_id = ?", (owner,))
cur.execute("DELETE FROM agent_turns WHERE owner_id = ?", (owner,))
cur.execute("DELETE FROM usage_events WHERE owner_id = ?", (owner,))
cur.execute("DELETE FROM control_settings WHERE key LIKE ?", (f"harness_session:{owner}:%",))
cur.execute("DELETE FROM conversations WHERE owner_id = ?", (owner,))
con.commit()
con.close()
PY
    then
      echo "warning: inbox cleanup failed for guest $id (continuing)" >&2
    fi
  done
else
  echo "warning: inbox-api container not found, skipping inbox cleanup" >&2
fi

TOKEN=$(grep ^ADMIN_TOKEN= /opt/auth/.env | cut -d= -f2)
# auth-сервис не публикует порт наружу: дёргаем /admin/cleanup изнутри контейнера
AUTH_CT=$(docker ps --filter name=auth-auth --format '{{.Names}}' | head -1)
[ -n "$AUTH_CT" ] && docker exec "$AUTH_CT" python - "$TOKEN" "$TTL_DAYS" <<'PY'
import sys, urllib.request
token, days = sys.argv[1], sys.argv[2]
req = urllib.request.Request(f"http://127.0.0.1:8000/admin/cleanup?days={days}", data=b"", method="POST")
req.add_header("X-Admin-Token", token)
print(urllib.request.urlopen(req, timeout=30).read().decode())
PY
echo "$(date -Is) cleaned guests older than $TTL_DAYS d: $(echo $guest_ids | wc -w)"
