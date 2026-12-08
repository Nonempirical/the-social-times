#!/bin/sh
# Hosting platforms (Railway, Docker volumes) mount the data folder as root. Give it to the
# unprivileged "app" user once, then run the server as that user.
set -e
mkdir -p "${DATA_DIR:-/data}"
if [ "$(id -u)" = "0" ]; then
  if [ "$(stat -c %u "${DATA_DIR:-/data}")" != "1000" ]; then
    chown -R app:app "${DATA_DIR:-/data}"
  fi
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi
exec "$@"
