#!/usr/bin/env sh
# 知源 Knowledge Ark 的跨平台启动器。
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

if [ -n "${KA_PYTHON:-}" ]; then
  PY="$KA_PYTHON"
elif [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi

PYTHONUTF8=1 exec "$PY" -m knowledge_ark "$@"
