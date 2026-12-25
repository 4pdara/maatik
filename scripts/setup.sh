#!/usr/bin/env bash
# Prepares a fresh clone: turns the git hooks on and installs what scripts/check.sh needs.
# Safe to run again: an install whose lockfile has not changed is skipped.
set -euo pipefail
cd "$(dirname "$0")/.."

git config core.hooksPath .githooks

# install <directory that is filled> <files that decide what is installed> -- <command>
install() {
  local stamp="$1/.setup-stamp" want files=()
  shift
  while [ "$1" != "--" ]; do files+=("$1"); shift; done
  shift
  want="$(git hash-object "${files[@]}" | tr '\n' ' ')"
  [ "$(cat "$stamp" 2>/dev/null || true)" = "$want" ] && return
  echo "setup: ${files[0]}"
  rm -f "$stamp"
  "$@"
  printf '%s' "$want" >"$stamp"
}
node_install() { (cd "$1" && npm ci --no-audit --no-fund --loglevel=error); }
python_install() {
  local py=python3
  command -v "$py" >/dev/null || py=python
  "$py" -m venv tools/checks/.venv
  local bin=tools/checks/.venv/bin
  [ -d "$bin" ] || bin=tools/checks/.venv/Scripts
  "$bin/python" -m pip install --quiet --disable-pip-version-check -r tools/checks/requirements.txt
}

for dir in tools/checks web; do
  install "$dir/node_modules" "$dir/package-lock.json" "$dir/package.json" -- node_install "$dir"
done
install tools/checks/.venv tools/checks/requirements.txt -- python_install
echo "setup: ready, git hooks are on"
