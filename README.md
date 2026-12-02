# kensho-bot

企業・自治体・団体が主催する Web 応募型の懸賞を毎日収集し、公式ページを検証して日報にまとめる bot。

## 流れ
1. **収集** `kensho/sources.py`
   - Gemini の Google 検索グラウンディングで、テーマ別（`config.SEARCH_THEMES`）に受付中の懸賞を検索
   - PR TIMES のキーワードページから懸賞系リリースを取得
   - robots.txt で AI クローラを拒否しているサイトやまとめサイトは本文を取得しない（`config.BLOCKED_DOMAINS` / `AGGREGATOR_DOMAINS`）
2. **検証** `kensho/verify.py` — 公式ページを取得（JS ページは Playwright で描画）し、Gemini で構造化抽出
3. **判定** `kensho/classify.py` — 個人主催・購入必須・締切済み・作品公募などを除外し、次に振り分け
   - 自動応募候補 / Web・手動応募 / 会員登録が必要 / 企業公式SNS・手動
4. **日報** `kensho/report.py` → `reports/YYYY-MM-DD.md`、通知済み履歴は `data/seen.json`

## 実行
```
./daily.sh            # 本番（実行後に日報と履歴を commit & push）
python3 run.py --limit 10 --no-search   # 動作確認
```
Gemini API キーはクラウド環境のプロキシが注入する。ローカルでは `GEMINI_API_KEY` を設定。

## 方針
- 個人の SNS 懸賞は対象外。企業公式 SNS 懸賞はリンク通知のみ（X/Instagram 規約上、自動フォロー・RT はしない）
- 規約で機械的応募を禁止している懸賞は自動応募しない
