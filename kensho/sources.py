"""懸賞候補（リード）の収集。各リードは {url, source, hint} の dict。"""
import re
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup
from . import config, gemini

URL_RE = re.compile(r"https?://[^\s|)>\]\"'、。]+")


def _today():
    return dt.date.today().isoformat()


def search_theme(theme):
    prompt = f"""今日は{_today()}です。Google検索を使って、「{theme}」のうち、現在応募受付中のものを探してください。

条件:
- 主催が企業・団体・自治体であること（個人の企画は除外）
- Webフォーム、アンケート、クイズ、会員登録などWeb上で応募できる抽選型であること
- SNSのフォロー＆リポスト型、レシート・購入必須型、ハガキ専用は除外
- 締切が今日以降であること

できるだけ多く（最大15件）、主催者の公式キャンペーンページのURLを挙げてください。
まとめサイトのURLではなく公式URLを優先してください。
1行1件、次の形式のみで出力:
URL | 主催者 | 賞品 | 締切"""
    try:
        text = gemini.generate(config.SEARCH_MODEL, prompt, search=True)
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


def web_search():
    with ThreadPoolExecutor(max_workers=5) as ex:
        results = ex.map(search_theme, config.SEARCH_THEMES)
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
