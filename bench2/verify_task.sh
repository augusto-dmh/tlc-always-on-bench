#!/usr/bin/env bash
# usage: verify_task.sh <repo_dir> <merge_sha> <out_dir>
# Runs the test files the PR touched: on the merged code (expect pass) and on the parent with those test files overlaid.
set -u
repo=$1; m=$2; out=$3; mkdir -p "$out"
base=$(git -C "$repo" rev-parse "$m^1")
tests=$(git -C "$repo" diff --name-only --diff-filter=AM "$base" "$m" | grep -E '^tests/.*Test\.php$' | tr '\n' ' ')
echo "$tests" > "$out/test_files.txt"
for side in merged base; do
  wt="$out/wt-$side"; rm -rf "$wt"
  [ $side = merged ] && git -C "$repo" worktree add -q --detach "$wt" "$m" || git -C "$repo" worktree add -q --detach "$wt" "$base"
  if [ $side = base ]; then git -C "$wt" checkout -q "$m" -- $(git -C "$repo" diff --name-only "$base" "$m" | grep -E '^tests/'); fi
  docker run --rm -v "$wt":/work -v bench-composer-cache:/root/.composer/cache -v bench-npm-cache:/root/.npm monica-bench:php85 bash -c '
    composer install --no-interaction --no-progress -q 2>&1 | tail -3
    [ -f .env ] || cp .env.example .env 2>/dev/null
    if [ -f package.json ] && [ ! -f public/build/manifest.json ]; then if grep -q packageManager.*bun package.json; then (bun install --frozen-lockfile >/dev/null 2>&1 && bun run build >/dev/null 2>&1) || echo FRONTEND_BUILD_FAILED; else (npm ci --no-audit --no-fund >/dev/null 2>&1 && npm run build >/dev/null 2>&1) || echo FRONTEND_BUILD_FAILED; fi; fi
    php artisan key:generate -q 2>/dev/null; touch database/database.sqlite 2>/dev/null
    runner=vendor/bin/pest; [ -x $runner ] || runner=vendor/bin/phpunit
    php -d memory_limit=-1 $runner --log-junit /work/junit.xml '"$tests"' 2>&1 | sed "s/\x1b\[[0-9;]*m//g" | tail -25
  ' > "$out/$side.log" 2>&1
  cp "$wt/junit.xml" "$out/junit-$side.xml" 2>/dev/null
  echo "== $side: $(grep -E 'Tests:|OK \(|FAILURES|ERRORS' "$out/$side.log" | tail -2 | tr '\n' ' ')"
done
