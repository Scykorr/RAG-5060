#!/usr/bin/env bash
# Linux installer for RAG-5060 + fast_aggregation. Idempotent; does not wipe volumes.
# Default: core stack without Ollama. --with-ollama enables --profile ollama (ignored if fastagg up unless --force).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FASTAGG_URL="${FASTAGG_URL:-}"
UI_PORT="${RAG_UI_PORT:-28080}"
SKIP_SMOKE="${SKIP_SMOKE:-0}"
WITH_OLLAMA=0
FORCE=0

usage() {
  cat <<EOF
Usage: $0 [--with-ollama] [--force] [--skip-smoke]
  --with-ollama  docker compose --profile ollama (ignored if fastagg found, unless --force)
  --force        allow ollama profile even when fastagg is up (VRAM warning)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --with-ollama) WITH_OLLAMA=1 ;;
    --force) FORCE=1 ;;
    --skip-smoke) SKIP_SMOKE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown arg: $1"; usage; exit 1 ;;
  esac
  shift
done

say() { printf '%s\n' "$*"; }
die() { say "FAIL: $*"; exit 1; }

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "нужна команда: $1"; }

need_cmd docker
docker compose version >/dev/null || die "нужен docker compose"

find_fastagg() {
  local u
  for u in ${FASTAGG_URL:-} http://127.0.0.1:11435 http://localhost:11435 http://host.docker.internal:11435; do
    [ -z "$u" ] && continue
    if curl -fsS --max-time 3 "$u/fastagg/health" >/tmp/rag-fa-health.json 2>/dev/null; then
      echo "$u"
      return 0
    fi
  done
  return 1
}

say "=== RAG-5060 install (Linux) ==="
say "root=$ROOT"
FA=""
if FA="$(find_fastagg)"; then
  say "fastagg=$FA"
  if ! grep -E '"n_ctx"|"device"|"placement"' /tmp/rag-fa-health.json >/dev/null; then
    say "ПРЕДУПРЕЖДЕНИЕ: обновите fast_aggregation (нет n_ctx/device/placement в embedding health)"
  fi
else
  say "ПРЕДУПРЕЖДЕНИЕ: fastagg не найден"
fi

PROFILE_ARGS=()
USE_OLLAMA=0
if [ "$WITH_OLLAMA" = "1" ]; then
  if [ -n "$FA" ] && [ "$FORCE" != "1" ]; then
    say "ПРЕДУПРЕЖДЕНИЕ: fastagg найден — --with-ollama игнорируется (нужен --force)"
  elif [ -n "$FA" ] && [ "$FORCE" = "1" ]; then
    say "ПРЕДУПРЕЖДЕНИЕ: fastagg + --profile ollama — конкуренция за VRAM"
    USE_OLLAMA=1
  else
    USE_OLLAMA=1
  fi
fi
if [ "$USE_OLLAMA" = "1" ]; then
  PROFILE_ARGS=(--profile ollama)
  say "compose: --profile ollama"
else
  say "compose: core (без контейнера ollama)"
fi

ENV_FILE="$ROOT/.env"
if [ ! -f "$ENV_FILE" ]; then
  cp "$ROOT/.env.example" "$ENV_FILE"
  PW="$(openssl rand -hex 12 2>/dev/null || head -c 16 /dev/urandom | xxd -p)"
  SS="$(openssl rand -hex 16 2>/dev/null || head -c 24 /dev/urandom | xxd -p)"
  sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$PW/" "$ENV_FILE"
  sed -i "s/^SESSION_SECRET=.*/SESSION_SECRET=$SS/" "$ENV_FILE"
  say "создан .env (пароли сгенерированы)"
else
  say "сохранён существующий .env"
fi

if [ -n "$FA" ] && [ "$USE_OLLAMA" != "1" ]; then
  grep -q '^OLLAMA_HOST=' "$ENV_FILE" && sed -i "s|^OLLAMA_HOST=.*|OLLAMA_HOST=$FA|" "$ENV_FILE" || echo "OLLAMA_HOST=$FA" >>"$ENV_FILE"
  grep -q '^FASTAGG_URL=' "$ENV_FILE" && sed -i "s|^FASTAGG_URL=.*|FASTAGG_URL=$FA|" "$ENV_FILE" || echo "FASTAGG_URL=$FA" >>"$ENV_FILE"
elif [ "$USE_OLLAMA" = "1" ] && [ -z "$FA" ]; then
  grep -q '^OLLAMA_HOST=' "$ENV_FILE" && sed -i "s|^OLLAMA_HOST=.*|OLLAMA_HOST=http://ollama:11434|" "$ENV_FILE" || echo "OLLAMA_HOST=http://ollama:11434" >>"$ENV_FILE"
fi
grep -q '^RAG_UI_PORT=' "$ENV_FILE" && sed -i "s/^RAG_UI_PORT=.*/RAG_UI_PORT=$UI_PORT/" "$ENV_FILE" || echo "RAG_UI_PORT=$UI_PORT" >>"$ENV_FILE"

if [ -n "$FA" ] && [ -f "$ROOT/scripts/models/bootstrap.py" ]; then
  python3 "$ROOT/scripts/models/bootstrap.py" --fastagg "$FA" || say "bootstrap завершился с ошибкой (можно повторить позже)"
fi

cd "$ROOT"
docker compose -f docker-compose.yml -f docker-compose.fastagg.yml "${PROFILE_ARGS[@]}" up -d --build

UI="http://127.0.0.1:$UI_PORT"
for i in $(seq 1 60); do
  if curl -fsS "$UI/api/health" >/dev/null 2>&1; then
    say "PASS: API ready $UI"
    curl -fsS "$UI/api/health" | tee /tmp/rag-health.json >/dev/null || true
    curl -fsS "$UI/api/capabilities" >/tmp/rag-caps.json 2>/dev/null || true
    break
  fi
  sleep 3
  [ "$i" = 60 ] && die "API не ready: $UI/api/health"
done

if [ "$SKIP_SMOKE" != "1" ]; then
  say "Smoke через PowerShell-эквивалент: загрузите samples/ вручную или используйте install.ps1 на Windows."
  say "Быстрая проверка health уже PASS."
fi

say "Готово: $UI"
