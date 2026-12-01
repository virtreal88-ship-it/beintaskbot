#!/bin/sh
set -eu
umask 077
if [ "$(id -u)" = 0 ]; then
    chown tiktok:tiktok /data
    chmod 700 /data
    exec runuser -u tiktok -- python railway_runtime.py
fi
exec python railway_runtime.py
