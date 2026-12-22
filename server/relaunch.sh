#!/bin/sh
cd "$(dirname "$0")" || exit 1
sleep 2
if command -v python3 >/dev/null 2>&1; then
  PY=python3
else
  PY=python
fi
nohup "$PY" -u server.py >> relaunch.log 2>&1 &
exit 0
