#!/bin/sh
# Lan dau: tao moi truong Python va cai thu vien. Cac lan sau: mo thang web app.
set -e
cd "$(dirname "$0")"
V=ontomas-run/.venv
if [ ! -f "$V/da_cai.txt" ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Can Python 3.11 tro len."; exit 1; }
  python3 -m venv "$V"
  "$V/bin/python" -m pip install -r ontomas-run/requirements.txt
  echo ok > "$V/da_cai.txt"
fi
[ -f ontomas-run/.env ] || cp ontomas-run/.env.example ontomas-run/.env
cd ontomas-web
exec "../$V/bin/python" app.py "$@"
