#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${1:-$HOME/.gemini/config/plugins/aistudio-fallback}"

PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [[ -z "$PYTHON_BIN" ]]; then
  echo "Error: python3 not found in PATH." >&2
  exit 1
fi

mkdir -p "$TARGET_DIR"
if [[ "$SRC_DIR" != "$TARGET_DIR" ]]; then
  tar -C "$SRC_DIR" \
    --exclude='.git' \
    --exclude='data' \
    --exclude='ui/node_modules' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    --exclude='*.zip' \
    -cf - . | tar -C "$TARGET_DIR" -xf -
fi

"$PYTHON_BIN" - "$TARGET_DIR" "$PYTHON_BIN" <<'PY'
import json
import shlex
import sys
from pathlib import Path

target = Path(sys.argv[1]).resolve()
py = sys.argv[2]

mcp_cfg = {
    "mcpServers": {
        "aistudio-fallback": {
            "command": py,
            "args": ["-u", str(target / "scripts" / "mcp_server.py"), "--data-dir=${PLUGIN_DATA}"],
            "env": {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
        }
    }
}
hooks_cfg = {
    "aistudio-quota-handoff": {
        "Stop": [
            {
                "type": "command",
                "command": f"{shlex.quote(py)} -u scripts/stop_hook.py",
                "timeout": 10,
            }
        ]
    }
}

(target / "mcp_config.json").write_text(json.dumps(mcp_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(target / "hooks.json").write_text(json.dumps(hooks_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

echo "✅ Installed aistudio-fallback to: $TARGET_DIR"
echo "   Python: $PYTHON_BIN"
