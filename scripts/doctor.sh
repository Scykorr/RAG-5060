#!/usr/bin/env bash
# Linux doctor for RAG-5060 — summary + zip under artifacts/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
WORK="$ROOT/artifacts/doctor-$STAMP"
mkdir -p "$WORK"
UI_PORT="${RAG_UI_PORT:-28080}"
UI="http://127.0.0.1:$UI_PORT"
if [ -f "$ROOT/.env" ]; then
  # shellcheck disable=SC1090
  set -a; . "$ROOT/.env"; set +a
  UI="http://127.0.0.1:${RAG_UI_PORT:-$UI_PORT}"
fi

say() { printf '%s\n' "$*"; }
save() { printf '%s\n' "$2" >"$WORK/$1"; }

GIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
save git.txt "$GIT"
docker version >"$WORK/docker-version.txt" 2>&1 || true
docker ps -a >"$WORK/docker-ps.txt" 2>&1 || true
nvidia-smi >"$WORK/nvidia-smi.txt" 2>&1 || save nvidia-smi.txt unavailable
VRAM="$(nvidia-smi --query-gpu=memory.free,memory.total --format=csv,noheader 2>/dev/null | head -n1 || true)"

FA=""
for u in ${FASTAGG_URL:-} http://127.0.0.1:11435 http://localhost:11435; do
  [ -z "$u" ] && continue
  if curl -fsS --max-time 3 "$u/fastagg/health" >"$WORK/fastagg-health.json" 2>/dev/null; then
    FA="$u"; break
  fi
done
save fastagg-url.txt "${FA:-NOT_FOUND}"

curl -fsS --max-time 15 "$UI/api/health" >"$WORK/rag-health.json" 2>/dev/null || save rag-health-error.txt "fail"
curl -fsS --max-time 30 "$UI/api/capabilities" >"$WORK/rag-capabilities.json" 2>/dev/null || true

say "=== RAG-5060 doctor ==="
say "RAG git:        $GIT"
say "UI:             $UI"
say "fastagg:        ${FA:-NOT_FOUND}"
say "VRAM free:      ${VRAM:-n/a}"
if [ -f "$WORK/rag-health.json" ]; then
  python3 - <<'PY' "$WORK/rag-health.json" "$WORK/rag-capabilities.json" 2>/dev/null || true
import json,sys
h=json.load(open(sys.argv[1]))
print("mode/backend:", "ollama" if h.get("ollama_profile_active") else "core", h.get("llm_backend"))
print("ollama_host:", h.get("ollama_host"), "fastagg_url:", h.get("fastagg_url"))
try:
  c=json.load(open(sys.argv[2]))
  emb=c.get("roles",{}).get("embedding",{})
  print("embedding:", emb.get("available"), "dim=", emb.get("dim"), "node=", emb.get("node"))
  print("index:", (c.get("index") or {}).get("state"), (c.get("index") or {}).get("hint"))
except Exception:
  pass
PY
fi
ZIP="$WORK.zip"
( cd "$(dirname "$WORK")" && zip -qr "$(basename "$ZIP")" "$(basename "$WORK")" ) || tar -czf "${WORK}.tgz" -C "$(dirname "$WORK")" "$(basename "$WORK")"
say "Диагностика: ${ZIP}"
