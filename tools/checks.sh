#!/usr/bin/env bash
# Every local check, independent parts at the same time. Usage: bash tools/checks.sh [MODULE ...]
# Without arguments: all test modules plus the static checks and the build.
# It works on a copy in $TMPDIR: a Windows drive seen from WSL is many times slower. Modules with
# slow tests are split into their classes.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PYTHONDONTWRITEBYTECODE=1
logs="$(mktemp -d)"
kopie="$(mktemp -d)"
trap 'rm -rf "$kopie"' EXIT
tar -cf - --exclude=__pycache__ --exclude=./dist --exclude=./.git . | tar -xf - -C "$kopie"
cd "$kopie"
LANGSAM=" test_tui_smoke test_regler test_service test_import test_config test_cpu test_cli test_imports_by_mode test_once_golden "
teil() {  # NAME COMMAND...: one line per part, the log only when it failed
    local name="$1" anfang=$SECONDS; shift
    if "$@" >"$logs/$name" 2>&1; then
        echo "ok    $name  $((SECONDS - anfang)) s  $(grep -E '^(Ran|OK)' "$logs/$name" | tr '\n' ' ')"
    else
        echo "FAIL  $name  (exit $?)"; tail -n 60 "$logs/$name" | sed 's/^/      | /'
        touch "$logs/.failed"
    fi
}
bauen() {
    local a b; a="$(mktemp -d)"
    python3 tools/build.py --out "$a/a.pyz" && python3 tools/build.py --out "$a/b.pyz" &&
        cmp "$a/a.pyz" "$a/b.pyz" && python3 "$a/a.pyz" --version || return 1
    if python3 -m zipfile -l "$a/a.pyz" | grep -q '\.pyc'; then echo "bytecode in the archive"; return 1; fi
    rm -r "$a"
}
export -f teil bauen; export logs
if [ $# -gt 0 ]; then module=("$@"); else
    module=(); for f in tests/test_*.py; do f="${f##*/}"; module+=("${f%.py}"); done
    teil names python3 tools/check_names.py src tests tools &
    teil i18n python3 tools/check_i18n.py &
    teil build bauen &
fi
klassen() {     # MODULE...: a line per module; for a slow one per class, for a terminal test per test
    local m; for m in "$@"; do
        case "$LANGSAM" in *" $m "*) ;; *) case "$m" in test_tui_*) ;; *) echo "$m"; continue ;; esac ;; esac
        python3 - "$m" <<'PY' || echo "$m"
import sys, unittest
def alle(suite):
    for teil in suite:
        if isinstance(teil, unittest.TestSuite): yield from alle(teil)
        else: yield teil
modul = sys.argv[1]
tests = list(alle(unittest.defaultTestLoader.loadTestsFromName("tests." + modul)))
einzeln = modul.startswith("test_tui_")
namen = list(dict.fromkeys(type(t).__name__ + ("." + t._testMethodName if einzeln else "") for t in tests))
wieder = [t for n in namen for t in alle(unittest.defaultTestLoader.loadTestsFromName(f"tests.{modul}.{n}"))]
if sorted(t.id() for t in tests) != sorted(t.id() for t in wieder):      # names that cannot be addressed one by one
    sys.exit(1)
print("\n".join(f"{modul}.{n}" for n in namen))
PY
    done
}
klassen "${module[@]}" | xargs -P 12 -I{} bash -c 'teil {} python3 -m unittest tests.{}'
wait
[ ! -e "$logs/.failed" ] && echo "ALL GREEN" || { echo "FAILED (logs: $logs)"; exit 1; }
