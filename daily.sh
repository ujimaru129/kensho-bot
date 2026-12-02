#!/usr/bin/env bash
# 毎朝の実行：収集 → 日報生成 → 履歴と日報をコミットして push
set -euo pipefail
cd "$(dirname "$0")"
git pull --ff-only origin main || true
python3 run.py "$@" > /tmp/kensho-run.log 2>&1 || { tail -30 /tmp/kensho-run.log; exit 1; }
git add data/seen.json reports/
if ! git diff --cached --quiet; then
  git commit -q -m "日報 $(date +%F)"
  for i in 1 2 3 4; do git push -q origin main && break || sleep $((2**i)); done
fi
echo "REPORT=reports/$(date +%F).md"
