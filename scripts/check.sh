#!/usr/bin/env bash
# All the quality checks in one command. The pre-push hook runs this same file.
#   scripts/check.sh           secrets, types, lint, tests of the engine, and that every workflow file is valid
#   scripts/check.sh --build   the same, and builds the site
#   scripts/check.sh --site    the same, builds the site and runs every browser test on it (about 2 minutes)
# Nothing here changes a file, reaches Modal or a real manuscript, or costs money. Runs every step even after a failure.
set -uo pipefail
cd "$(dirname "$0")/.."

mode=${1:-}
bin=tools/checks/node_modules/.bin
py=$PWD/tools/checks/.venv/bin/python
[ -x "$py" ] || py=$PWD/tools/checks/.venv/Scripts/python.exe
export PYTHONDONTWRITEBYTECODE=1 NEXT_TELEMETRY_DISABLED=1
# Git sets these for a hook; tools started from here must not inherit them.
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_PREFIX
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
names=()
pids=()

for dir in tools/checks/node_modules tools/checks/.venv web/node_modules; do
  if [ ! -d "$dir" ]; then
    echo "check: $dir is not installed. Run: bash scripts/setup.sh" >&2
    exit 1
  fi
done

# The steps do not depend on each other, so they run side by side.
step() {
  names+=("$1")
  local log="$logs/$((${#names[@]} - 1))"
  shift
  "$@" >"$log" 2>&1 &
  pids+=($!)
}

secrets() {
  git grep -Ilz '' | xargs -0 "$bin/secretlint" --secretlintrc tools/checks/secretlintrc.json --no-glob --no-gitignore
}
lint() {
  "$bin/eslint" -c tools/checks/eslint.config.mjs --suppressions-location tools/checks/eslint-suppressions.json web/src
}
# Without the types Next writes during a build: the build may be running right now.
types() { web/node_modules/.bin/tsc --noEmit -p tools/checks/tsconfig.web.json; }
# Without the keys of this machine: a test that reached for the real engine would fail, not spend.
engine() {
  (cd engine && env -u MODAL_TOKEN_ID -u MODAL_TOKEN_SECRET -u ANTHROPIC_API_KEY MODAL_CONFIG_PATH=/dev/null \
    PYTHONPATH="$PWD" "$py" -m pytest -q -p no:cacheprovider)
}
rules() {
  cd web && node --experimental-strip-types --no-warnings scripts/frames.test.mts \
    && node --experimental-strip-types --no-warnings scripts/check-engine-routes.mts
}
workflows() { "$py" tools/checks/workflows.py; }
site() {
  npm --prefix web run --silent build || return
  [ "$mode" = "--site" ] || return 0
  if ! (cd web && node -e 'require("playwright")' 2>/dev/null); then
    echo "Playwright is not installed here, and the browser tests need it."
    return 1
  fi
  PYTHON="$py" node web/scripts/e2e/run.mjs
}

step "secrets" secrets
step "types: site" types
step "lint: site" lint
step "lint: python" "$py" -m ruff check --config tools/checks/ruff.toml engine experiments desktop tools
step "tests: engine" engine
step "tests: line frames, and the site's way to the engine" rules
step "workflows" workflows
case $mode in
  --build) step "build: site" site ;;
  --site) step "build: site, and the browser tests" site ;;
esac

failed=()
for i in "${!names[@]}"; do
  if wait "${pids[$i]}"; then
    echo "ok    ${names[$i]}"
  else
    echo "FAIL  ${names[$i]}"
    tail -n 60 "$logs/$i" | sed 's/^/      /'
    failed+=("${names[$i]}")
  fi
done

if [ ${#failed[@]} -gt 0 ]; then
  echo "check: failed: ${failed[*]}" >&2
  exit 1
fi
echo "check: all passed"
