#!/bin/sh
# run-hook.sh -- runs one of git-kit's Python hook scripts.
#
# Usage: run-hook.sh <script path relative to the plugin root>
#
# Hooks do not receive the session env file that exports BOOTSTRAP_PYTHON to
# Bash tool calls, so an app started outside a login shell (the desktop app)
# runs hooks without it. Interpreter order: BOOTSTRAP_PYTHON when it is set and
# executable, else the bootstrap standalone install. The script re-execs itself
# under the plugin venv, so either base interpreter is enough. With neither,
# report the fix on stderr and exit 1 (a non-blocking hook error).
# Keep this portable sh (bash 3.2, zsh and dash).

set -u

_SCRIPT=${1:-}
if [ -z "$_SCRIPT" ]; then
    printf '%s\n' 'git-kit run-hook.sh: no script named' >&2
    exit 1
fi

case "$(uname -s 2>/dev/null || echo unknown)" in
    MINGW*|MSYS*|CYGWIN*) _STANDALONE_PY="${HOME:-}/.local/share/python-standalone/python/python.exe" ;;
    *) _STANDALONE_PY="${HOME:-}/.local/share/python-standalone/python/bin/python3" ;;
esac

if [ -n "${BOOTSTRAP_PYTHON:-}" ] && [ -x "$BOOTSTRAP_PYTHON" ]; then
    _PY=$BOOTSTRAP_PYTHON
elif [ -x "$_STANDALONE_PY" ]; then
    _PY=$_STANDALONE_PY
else
    printf '%s\n' "git-kit: no Python for the $_SCRIPT hook: BOOTSTRAP_PYTHON is unset and $_STANDALONE_PY is missing; run bootstrap run" >&2
    exit 1
fi

_ROOT=$(CDPATH= cd "$(dirname "$0")/.." 2>/dev/null && pwd -P) || {
    printf '%s\n' 'git-kit run-hook.sh: cannot resolve the plugin root' >&2
    exit 1
}
exec "$_PY" "$_ROOT/$_SCRIPT"
