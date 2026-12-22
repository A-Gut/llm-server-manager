#!/usr/bin/env sh
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  python3 client.py
else
  python client.py
fi
status=$?
if [ "$status" -ne 0 ]; then
  echo "Client exited with code $status"
  printf "Press Enter to close..."
  read -r _
fi
exit "$status"
