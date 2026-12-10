#!/usr/bin/env bash
# Pre-commit style scan of the work tree and git history.
# Prints file locations and pattern names. Never prints the matching text.
set -euo pipefail
cd "$(dirname "$0")/.."

fail=0
names=(
  coingecko_key
  xava_key
  openai_key
  aws_key
  private_key
  assigned_secret
)
regexes=(
  'CG-[A-Za-z0-9]{20,}'
  'xk_(live|test)_[A-Za-z0-9]{8,}'
  'sk-[A-Za-z0-9]{20,}'
  'AKIA[0-9A-Z]{16}'
  '-----BEGIN [A-Z ]*PRIVATE KEY-----'
  '(COINGECKO_API_KEY|XAVA_API_KEY)[[:space:]]*=[[:space:]]*[A-Za-z0-9_]{16,}'
)

note_hit() {
  echo "key_scan: HIT $1"
  fail=1
}

scan_tree() {
  local name="$1" regex="$2"
  local path
  while IFS= read -r path; do
    [[ -z "$path" ]] && continue
    note_hit "tree $path pattern=$name"
  done < <(grep -R -I -l -E -e "$regex" . \
    --exclude-dir=.git \
    --exclude-dir=.venv \
    --exclude-dir=runs \
    --exclude-dir=__pycache__ \
    --exclude-dir=.pytest_cache \
    --exclude=key_scan.sh \
    || true)
}

scan_history() {
  local name="$1" regex="$2"
  local commit path
  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    return 0
  fi
  while IFS= read -r commit; do
    [[ -z "$commit" ]] && continue
    while IFS= read -r path; do
      [[ -z "$path" ]] && continue
      case "$path" in
        scripts/key_scan.sh) continue ;;
      esac
      note_hit "history $commit $path pattern=$name"
    done < <(git grep -I -l -E -e "$regex" "$commit" 2>/dev/null || true)
  done < <(git rev-list --all)
}

for i in "${!names[@]}"; do
  scan_tree "${names[$i]}" "${regexes[$i]}"
  scan_history "${names[$i]}" "${regexes[$i]}"
done

if [[ "$fail" -ne 0 ]]; then
  echo "key_scan: failed"
  exit 1
fi
echo "key_scan: clean"
