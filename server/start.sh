#!/usr/bin/env sh
# Keep this Terminal window open across remote updates.
# server.py exits with 75 when an update requests restart; we relaunch in-place.
cd "$(dirname "$0")" || exit 1
export LLM_SERVER_MANAGER_WRAPPER=1
RESTART_CODE=75

while true; do
  if command -v python3 >/dev/null 2>&1; then
    python3 server.py
  else
    python server.py
  fi
  status=$?
  if [ "$status" -eq "$RESTART_CODE" ]; then
    echo ""
    echo "Remote update restart — relaunching in this terminal..."
    echo ""
    continue
  fi
  if [ "$status" -ne 0 ]; then
    echo "Server exited with code $status"
    printf "Press Enter to close..."
    read -r _
  fi
  exit "$status"
done
