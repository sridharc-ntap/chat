#!/bin/sh
set -eu

cd /app
exec python -m reflex run \
  --env prod \
  --backend-host 0.0.0.0 \
  --frontend-port 3000 \
  --backend-port 3000
