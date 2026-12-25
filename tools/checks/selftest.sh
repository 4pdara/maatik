#!/usr/bin/env bash
# Proves that the hooks stop what they should: breaks a throwaway copy of the repository in one way at a time and tries a
# real commit and a real push to a throwaway remote. Run it after changing .githooks/, scripts/ or tools/checks/.
# Needs scripts/setup.sh first.
set -uo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GIT_AUTHOR_NAME=selftest GIT_AUTHOR_EMAIL=selftest@localhost
export GIT_COMMITTER_NAME=selftest GIT_COMMITTER_EMAIL=selftest@localhost

# A copy of the files as they are on disk now, with its own remote.
make_copy() {
  local dir="$tmp/$1"
  git init -q --bare "$dir.git"
  mkdir "$dir"
  (cd "$root" && git ls-files -z --cached --others --exclude-standard | xargs -0 cp --parents -t "$dir")
  for d in tools/checks/node_modules web/node_modules; do cp -al "$root/$d" "$dir/$d" 2>/dev/null || cp -R "$root/$d" "$dir/$d"; done
  ln -s "$root/tools/checks/.venv" "$dir/tools/checks/.venv"
  cd "$dir" || exit 1
  git init -q -b main && echo /tools/checks/.venv >>.git/info/exclude
  git add -A && git commit -q -m base
  git remote add origin "$dir.git" && git push -q origin main 2>/dev/null
  git remote set-head origin main
  git config core.hooksPath .githooks
}
# Built here from parts, so this file does not itself look like it holds a key.
fake_key() { printf 'AI%s%s' "za" "$(printf 'Ab3dE%.0s' 1 2 3 4 5 6 7)"; }

failed=0
expect() { # expect <passes|stopped> <what> <command...>
  local want=$1 what=$2 got=passes
  shift 2
  "$@" >>out.log 2>&1 || got=stopped
  if [ "$got" = "$want" ]; then echo "ok    $what: $want"; else
    echo "FAIL  $what: expected $want, got $got"
    tail -n 25 out.log | sed 's/^/      /'
    failed=1
  fi
}
says() { grep -qF -- "$1" out.log; }
commit() { git add -A -- web engine docs .github && git commit -m "$1"; }
push() { git push origin main; }
remote_unchanged() { [ "$(git --git-dir="$PWD.git" rev-parse main)" = "$(git rev-parse HEAD~1)" ]; }

case_clean() {
  echo "// a harmless comment" >>web/src/lib/diff.ts
  expect passes "clean change, commit" commit clean
  expect passes "clean change, push" push
  expect passes "clean change, the site was built" says "ok    build: site"
}
# One push with a fault for every kind of check: each has to be named.
case_broken() {
  echo 'export const wrong: number = "text";' >>web/src/lib/types.ts
  printf 'def broken():\n    return missing_name\n' >engine/maatik_engine/broken.py
  printf 'def test_breaks():\n    assert 1 == 2\n' >engine/tests/test_broken.py
  printf 'on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps: []\n' >.github/workflows/broken.yml
  sed -i 's#^export const savePage.*#&\n  call(`v1/no-such-way/${slug}`) as never ||#' web/src/lib/api.ts
  expect passes "broken code, commit" commit broken
  expect stopped "broken code, push" push
  expect passes "broken code, nothing reached the remote" remote_unchanged
  for what in "FAIL  types: site" "FAIL  lint: python" "FAIL  tests: engine" "FAIL  workflows" "FAIL  build: site" "FAIL  tests: line frames, and the site's way to the engine"; do
    expect passes "broken code, reported: $what" says "$what"
  done
}
case_lint() {
  mkdir -p "web/src/app/q/[id]"
  printf 'async function work() {}\nexport function start() {\n  work();\n}\n' >"web/src/app/q/[id]/broken.tsx"
  expect stopped "unhandled promise, commit" commit lint
}
case_secret() {
  echo "key: $(fake_key)" >docs/leak.md
  expect stopped "secret, commit" commit secret
  expect stopped "secret, its value is not printed" says "$(fake_key)"
  git add docs && git commit -q --no-verify -m bypass
  expect stopped "secret, push after a commit that skipped the hook" push
  expect stopped "secret, its value is not printed on push" says "$(fake_key)"
}

pids=()
for name in clean broken lint secret; do
  (make_copy "$name" && "case_$name" && exit $failed) &
  pids+=($!)
done
result=0
for pid in "${pids[@]}"; do wait "$pid" || result=1; done
[ $result -eq 0 ] && echo "selftest: all passed" || echo "selftest: failed" >&2
exit $result
