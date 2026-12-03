#!/usr/bin/env bash
# 毎朝の実行：収集 → 日報生成 → 履歴と日報をコミットして push
set -euo pipefail
export TZ=Asia/Tokyo   # 日付は日本時間で決める
cd "$(dirname "$0")"
git pull --ff-only origin main || true
python3 -c "import anthropic" 2>/dev/null || pip install -q -r requirements.txt
[ -d node_modules/@anthropic-ai/sdk ] || npm install -q --no-audit --no-fund
python3 run.py "$@" > /tmp/kensho-run.log 2>&1 || { tail -30 /tmp/kensho-run.log; exit 1; }
python3 apply.py >> /tmp/kensho-run.log 2>&1 || echo "[apply] 失敗（ログ参照）"
grep '^\[apply\]' /tmp/kensho-run.log || true
touch data/entries.jsonl
touch data/usage.jsonl
touch data/daily_stats.jsonl
git add data/seen.json data/entries.jsonl data/checked_leads.json data/usage.jsonl data/daily_stats.jsonl reports/
if ! git diff --cached --quiet; then
  git commit -q -m "日報 $(date +%F)"
  for i in 1 2 3 4; do git push -q origin main && break || sleep $((2**i)); done
fi
echo "REPORT=reports/$(date +%F).md"
