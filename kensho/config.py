"""設定値。検索クエリや閾値はここで調整する。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
REPORT_DIR = ROOT / "reports"
SEEN_PATH = DATA_DIR / "seen.json"

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
# 認証はプロキシが注入する。ローカル実行時は GEMINI_API_KEY を設定。
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "dummy")
SEARCH_MODEL = os.environ.get("KENSHO_SEARCH_MODEL", "gemini-3.5-flash")
SEARCH_THINKING = os.environ.get("KENSHO_SEARCH_THINKING", "low")
EXTRACT_MODEL = os.environ.get("KENSHO_EXTRACT_MODEL", "gemini-3.5-flash")

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"

# 検索テーマ。1テーマにつき1回、Gemini の Google 検索グラウンディングを呼ぶ。
SEARCH_THEMES = [
    "食品メーカーのプレゼントキャンペーン",
    "飲料・お酒メーカーのプレゼントキャンペーン",
    "お菓子・スイーツのプレゼントキャンペーン",
    "日用品・洗剤・化粧品メーカーのプレゼントキャンペーン",
    "家電・ガジェットが当たるキャンペーン",
    "旅行・宿泊券・レジャーチケットが当たるキャンペーン",
    "商品券・ギフトカード・電子マネー・ポイントが当たるキャンペーン",
    "アンケートに答えて当たるキャンペーン",
    "クイズに答えて当たるキャンペーン",
    "自治体・観光協会の特産品プレゼントキャンペーン",
    "スーパー・ドラッグストア・小売チェーンのプレゼントキャンペーン",
    "雑誌・出版社・メディアの読者プレゼント",
    "金融・保険・通信会社のプレゼントキャンペーン",
    "年末年始・お年玉・クリスマスのプレゼントキャンペーン",
    "大量当選（100名以上）のプレゼントキャンペーン",
]

# robots.txt で AI/Claude 系クローラを拒否しているサイトは取得しない
BLOCKED_DOMAINS = {
    "koubo.jp", "chance.com", "x.com", "twitter.com", "instagram.com",
    "facebook.com", "tiktok.com", "threads.net", "line.me",
}
# 懸賞まとめサイト：リードとしては使うが本文取得はしない（公式URLを探し直す）
AGGREGATOR_DOMAINS = {
    "ken-kaku.com", "kenshou.club", "camnavi.net", "hatenablog.jp", "vdpro.jp",
    "knshow.com", "kensyou.net", "chance-it.jp", "appare.com", "kensho-news.com",
    "kenshou-seikatsu.com", "present-campaign.net", "kenshoku.net", "kensyo.jp",
}

MAX_WORKERS = 8
PAGE_TEXT_LIMIT = 14000

# 一度確認したリード URL は、この日数のあいだ再抽出しない（費用削減）
RECHECK_DAYS = int(os.environ.get("KENSHO_RECHECK_DAYS", "7"))
CHECKED_PATH = DATA_DIR / "checked_leads.json"

# ---- 予算（USD）。月6,000円 ≒ $40 を上限とする ----
MONTHLY_BUDGET_USD = float(os.environ.get("KENSHO_MONTHLY_BUDGET_USD", "40"))
DAILY_BUDGET_USD = float(os.environ.get("KENSHO_DAILY_BUDGET_USD", "1.3"))
USAGE_LOG = DATA_DIR / "usage.jsonl"
# 検索テーマは2日で一巡（偶数日/奇数日で半分ずつ）
THEME_ROTATION_DAYS = int(os.environ.get("KENSHO_THEME_ROTATION_DAYS", "2"))
# AIのWeb検索をする曜日（0=月…6=日）。他の日は懸賞サイト（portals）と PR TIMES だけで収集する
SEARCH_WEEKDAYS = [int(x) for x in os.environ.get("KENSHO_SEARCH_WEEKDAYS", "0,2,4").split(",") if x.strip()]
