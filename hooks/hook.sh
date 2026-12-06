#!/usr/bin/env bash
# Compatibility: sessions launched before 0.5.0 have this path in their settings.
# The real hook is lienzo/hook.sh. It never breaks a session: it always exits 0.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../lienzo/hook.sh" "$@"
