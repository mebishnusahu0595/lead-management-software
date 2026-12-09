#!/bin/bash
# Create a separate CRM for one company: its own site, database, users, leads and
# lead sources (IndiaMART / JustDial / Facebook keys). No company can see another's data.
#
# Run inside the frappe-bench folder:
#   DB_ROOT_PASSWORD=... ./new-company.sh <name> [admin-password]
#   e.g. ./new-company.sh abctraders   ->  abctraders.zexton.com
#
# BASE_DOMAIN defaults to zexton.com; use BASE_DOMAIN=localhost on a dev machine.
set -euo pipefail

NAME="${1:?usage: new-company.sh <name> [admin-password]}"
[[ "$NAME" =~ ^[a-z0-9-]+$ ]] || { echo "Name may only contain a-z, 0-9 and -"; exit 1; }
SITE="$NAME.${BASE_DOMAIN:-zexton.com}"
PASSWORD="${2:-$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)}"

if [ -d "sites/$SITE" ]; then
    echo "$SITE already exists"
    exit 1
fi

bench new-site "$SITE" \
    --admin-password "$PASSWORD" \
    ${DB_ROOT_PASSWORD:+--mariadb-root-password "$DB_ROOT_PASSWORD"} \
    --install-app crm

# IndiaMART / Facebook background sync runs on the scheduler
bench --site "$SITE" enable-scheduler

echo
echo "Company CRM ready: https://$SITE/crm"
echo "Login: Administrator / $PASSWORD"
echo "On a production server also run: bench setup nginx && sudo service nginx reload"
