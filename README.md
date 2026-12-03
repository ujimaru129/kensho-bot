# kensho-bot

企業・自治体・団体が主催する Web 応募型の懸賞を毎日収集し、公式ページを検証して日報にまとめる bot。

## 流れ
1. **収集** `kensho/sources.py`
   - Gemini の Google 検索グラウンディングで、テーマ別（`config.SEARCH_THEMES`）に受付中の懸賞を検索
   - PR TIMES のキーワードページから懸賞系リリースを取得
   - 懸賞サイト（Lucky Dip!・懸賞天晴・懸賞当確）の一覧から公式ページURLを取得（kensho/portals.py。情報源としてのみ使用）
   - AIのWeb検索は月・水・金のみ（KENSHO_SEARCH_WEEKDAYS）
   - robots.txt で AI クローラを拒否しているサイトやまとめサイトは本文を取得しない（`config.BLOCKED_DOMAINS` / `AGGREGATOR_DOMAINS`）
2. **検証** `kensho/verify.py` — 公式ページを取得（JS ページは Playwright で描画）し、Gemini で構造化抽出
3. **判定** `kensho/classify.py` — 個人主催・購入必須・締切済み・作品公募などを除外し、次に振り分け
   - 自動応募候補 / Web・手動応募 / 会員登録が必要 / 企業公式SNS・手動
4. **日報** `kensho/report.py` → `reports/YYYY-MM-DD.md`、通知済み履歴は `data/seen.json`

## LLM の使い分け
- 検索: Gemini（Google 検索グラウンディング）→ 失敗時は Claude Haiku 5.5 の Web 検索（`KENSHO_SEARCH=auto|gemini|claude`）
- 抽出・判定: Claude Haiku 5.5（`KENSHO_LLM=claude|gemini`）
- 自動応募: Claude Sonnet 5.5（`KENSHO_APPLY_CLAUDE_MODEL`、拒否時は server-side fallback）
- 予算: 1日 $1.3 / 月 $40 で自動停止（`data/usage.jsonl` に記録）
- Claude の API キーは `ANTHROPIC_API_KEY` または `GEO_ANTHROPIC_API_KEY` から読む
- 7日以内に確認済みのリード URL は再抽出しない（`data/checked_leads.json`）
- 日報末尾に API 使用量と概算費用を表示

## 実行
```
./daily.sh            # 本番（実行後に日報と履歴を commit & push）
python3 run.py --limit 10 --no-search   # 動作確認
```
Gemini API キーはクラウド環境のプロキシが注入する。ローカルでは `GEMINI_API_KEY` を設定。

## 自動応募（apply.py / kensho/apply.js）
- 環境変数 `KENSHO_SEI` `KENSHO_MEI` `KENSHO_SEI_KANA` `KENSHO_MEI_KANA` `KENSHO_EMAIL` `KENSHO_TEL` `KENSHO_ZIP` `KENSHO_PREF` `KENSHO_CITY` `KENSHO_ADDR1`（必須）、`KENSHO_ADDR2` `KENSHO_BIRTH`(YYYY-MM-DD) `KENSHO_GENDER`（任意）
- 個人情報は LLM に送らず、`{{SEI}}` 等のプレースホルダで欄の対応付けだけを LLM が行う
- CAPTCHA・ログイン必須・規約で自動応募禁止のものは応募せず、日報で手動対応を依頼
- `python3 apply.py --dry-run --max 5` で送信直前までの試運転（ダミーデータ）

## 方針
- 個人の SNS 懸賞は対象外。企業公式 SNS 懸賞はリンク通知のみ（X/Instagram 規約上、自動フォロー・RT はしない）
- 規約で機械的応募を禁止している懸賞は自動応募しない
