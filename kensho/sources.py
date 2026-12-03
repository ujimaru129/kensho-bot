"""懸賞候補（リード）の収集。各リードは {url, source, hint} の dict。"""
import re
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup
import os
from . import config, gemini, llm

URL_RE = re.compile(r"https?://[^\s|)>\]\"'、。]+")


def _today():
    return dt.date.today().isoformat()


SEARCH_PROVIDER = os.environ.get("KENSHO_SEARCH", "auto")  # auto: Gemini → 失敗時 Claude
SEARCH_CLAUDE_MODEL = os.environ.get("KENSHO_SEARCH_CLAUDE_MODEL", "claude-haiku-5-5")
SEARCH_MAX_USES = int(os.environ.get("KENSHO_SEARCH_MAX_USES", "4"))
SEARCH_FEE_USD = 0.01  # Claude Web検索 1回あたり


def _search_claude(prompt):
    import anthropic
    try:
        haiku = "haiku" in SEARCH_CLAUDE_MODEL
        params = dict(
            model=SEARCH_CLAUDE_MODEL,
            max_tokens=16000,
            output_config={"effort": "low"},
            # Haiku は基本版、Sonnet/Opus は動的フィルタ付きの新版
            tools=[{"type": "web_search_20250305" if haiku else "web_search_20260209",
                    "name": "web_search", "max_uses": SEARCH_MAX_USES,
                    "user_location": {"type": "approximate", "country": "JP", "timezone": "Asia/Tokyo"}}],
            messages=[{"role": "user", "content": prompt}],
        )
        if haiku:
            r = llm._claude().messages.create(**params)
        else:  # 拒否時に自動で別モデルへ切り替える
            r = llm._claude().beta.messages.create(
                **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Claude API {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError(f"Claude API connection: {e}") from e
    llm.record(SEARCH_CLAUDE_MODEL, r.usage.input_tokens, r.usage.output_tokens)
    stu = getattr(r.usage, "server_tool_use", None)
    llm.record_searches(getattr(stu, "web_search_requests", 0) or 0)
    return "\n".join(b.text for b in r.content if b.type == "text")


EXCLUDE_HINT = ""  # 応募済みの懸賞（run.py が設定）


def search_theme(theme):
    prompt = f"""今日は{_today()}です。Google検索を使って、「{theme}」のうち、現在応募受付中のものを探してください。

条件:
- 主催が企業・団体・自治体であること（個人の企画は除外）
- Webフォーム、アンケート、クイズ、会員登録などWeb上で応募できる抽選型であること
- SNSのフォロー＆リポスト型、レシート・購入必須型、ハガキ専用は除外
- 締切が今日以降であること

できるだけ多く（最大15件）、主催者の公式キャンペーンページのURLを挙げてください。
まとめサイト（koubo.jp、ken-kaku.com 等）で見つけた懸賞も、主催者名で検索し直して主催者公式のURLに置き換えて挙げてください。
個別ページが特定できない場合は、その主催者の公式キャンペーン一覧ページのURLでも構いません。少なくとも10件を目標にしてください。
{("次の懸賞は応募済みなので挙げないこと:" + chr(10) + EXCLUDE_HINT + chr(10)) if EXCLUDE_HINT else ""}
1行1件、次の形式のみで出力:
URL | 主催者 | 賞品 | 締切"""
    try:
        if SEARCH_PROVIDER == "claude":
            text = _search_claude(prompt)
        else:
            try:
                text = gemini.generate(config.SEARCH_MODEL, prompt, search=True, retries=1)
            except RuntimeError as e:
                if SEARCH_PROVIDER != "auto":
                    raise
                print(f"[search] Gemini失敗→Claudeで検索: {str(e)[:80]}")
                text = _search_claude(prompt)
    except RuntimeError as e:
        print(f"[search] {theme}: {e}")
        return []
    leads = []
    for line in text.splitlines():
        m = URL_RE.search(line)
        if not m:
            continue
        leads.append({"url": m.group(0).rstrip(".,*"), "source": "web検索",
                      "hint": line.strip()[:300]})
    print(f"[search] {theme}: {len(leads)}件")
    return leads


def todays_themes(today=None):
    """テーマを THEME_ROTATION_DAYS 日で一巡させる（費用削減）。"""
    today = today or dt.date.today()
    n = max(1, config.THEME_ROTATION_DAYS)
    wd = config.SEARCH_WEEKDAYS
    if today.weekday() in wd:  # 検索する日だけで数えて一巡させる
        k = (today.isocalendar()[1] * len(wd) + wd.index(today.weekday())) % n
    else:
        k = today.toordinal() % n
    return [t for i, t in enumerate(config.SEARCH_THEMES) if i % n == k]


def web_search():
    themes = todays_themes()
    print(f"[search] 本日のテーマ {len(themes)}/{len(config.SEARCH_THEMES)}")
    with ThreadPoolExecutor(max_workers=5) as ex:
        results = ex.map(search_theme, themes)
    return [lead for r in results for lead in r]


PRTIMES_KEYWORDS = ["プレゼントキャンペーン", "キャンペーン", "プレゼント"]


def prtimes(max_per_keyword=40):
    leads, seen = [], set()
    for kw in PRTIMES_KEYWORDS:
        url = f"https://prtimes.jp/topics/keywords/{quote(kw)}"
        try:
            r = requests.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f"[prtimes] {kw}: {e}")
            continue
        soup = BeautifulSoup(r.text, "lxml")
        n = 0
        for a in soup.select('a[href*="/main/html/rd/p/"]'):
            href = "https://prtimes.jp" + a["href"].split("?")[0] if a["href"].startswith("/") else a["href"]
            title = a.get_text(" ", strip=True)
            if href in seen:
                continue
            seen.add(href)
            # タイトルで懸賞っぽいものに限定（「当たる」「プレゼント」「抽選」など）
            if title and not re.search(r"当たる|プレゼント|抽選|名様|キャンペーン", title):
                continue
            leads.append({"url": href, "source": "PR TIMES", "hint": title[:200]})
            n += 1
            if n >= max_per_keyword:
                break
        print(f"[prtimes] {kw}: {n}件")
    return leads


def collect():
    return web_search() + prtimes()
