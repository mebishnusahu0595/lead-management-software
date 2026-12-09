#!/bin/bash
set -e

if [ -f "/home/frappe/frappe-bench/sites/crm.localhost/site_config.json" ]; then
    echo "Site already exists, skipping init"
    cd /home/frappe/frappe-bench
    grep -q -- '--host 0.0.0.0' ./Procfile || sed -i 's/bench serve/bench serve --host 0.0.0.0/' ./Procfile
    exec bench start
fi

if [ ! -d "/home/frappe/frappe-bench/apps/frappe" ]; then
    echo "Creating new bench..."
    bench init --skip-redis-config-generation frappe-bench --version develop
fi

cd /home/frappe/frappe-bench

# MariaDB 11.8 client requires SSL by default; disable if server has none
printf "[client]\nskip-ssl\n" > ~/.my.cnf

# Use containers instead of localhost
bench set-mariadb-host mariadb
bench set-redis-cache-host redis://redis:6379
bench set-redis-queue-host redis://redis:6379
bench set-redis-socketio-host redis://redis:6379

# Remove redis, watch from Procfile and bind web server to 0.0.0.0 for Docker port forwarding
sed -i '/redis/d' ./Procfile
sed -i '/watch/d' ./Procfile
sed -i 's/bench serve/bench serve --host 0.0.0.0/' ./Procfile

# Copy local Vaniki CRM app (including uncommitted edits, excluding host node_modules)
mkdir -p apps/crm
tar --exclude='frontend/node_modules' --exclude='node_modules' -cf - -C /workspace/crm-local . | tar -xf - -C apps/crm
printf "frappe\ncrm\n" > sites/apps.txt
bench pip install -e ./apps/crm
(cd apps/crm && yarn install)
bench build --app crm

# Wait for MariaDB to accept connections
until mariadb-admin ping -h mariadb -u root -p123 --silent; do
    echo "Waiting for MariaDB..."
    sleep 2
done

bench new-site crm.localhost \
    --force \
    --mariadb-root-password 123 \
    --admin-password admin \
    --no-mariadb-socket

bench --site crm.localhost install-app crm
bench --site crm.localhost set-config developer_mode 1
bench --site crm.localhost set-config mute_emails 1
bench --site crm.localhost set-config server_script_enabled 1
bench --site crm.localhost clear-cache
bench use crm.localhost

exec bench start
