#!/data/data/com.termux/files/usr/bin/bash
set -e
cd "$(dirname "$0")"
# carrega .env se existir
if [ -f .env ]; then
  set -a; source .env; set +a
fi
echo "Abrindo site da IA em http://127.0.0.1:${PORT:-8080}"
exec python web/server.py
