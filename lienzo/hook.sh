#!/usr/bin/env bash
# hook.sh <Event> [hive] — the hook of the sessions of a hive (see hooks.py, next to this file).
# Set by each hive's settings (hives/<slug>/settings.json) or by `lienzo hook-all`.
# It never breaks a session: it always exits 0.
ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
timeout 15 python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); from lienzo import hooks; sys.exit(hooks.main(sys.argv[2:]))
' "$ROOT" "$@" || true
exit 0
