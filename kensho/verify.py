"""リードの公式ページを開き、LLM で懸賞情報を構造化・判定する。"""
import json
import re
import subprocess
import datetime as dt
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, urljoin
import requests
from bs4 import BeautifulSoup
from . import config, llm

RENDER_JS = Path(__file__).with_name("render.js")


def domain(url):
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.")


def domain_in(url, domains):
    d = domain(url)
    return any(d == x or d.endswith("." + x) for x in domains)


def canonical(url):
    p = urlsplit(url)
    path = p.path.rstrip("/") or "/"
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]  # www あり・なしを同一視（二重応募防止）
    return urlunsplit(("https", host, path, "", ""))


def fetch(url):
    """(final_url, title, text, links) を返す。本文が薄ければ Playwright で描画する。"""
    title, text, links, final = "", "", [], url
    try:
        r = requests.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=30)
        if r.status_code >= 400:
            raise requests.HTTPError(f"HTTP {r.status_code}")
        r.encoding = r.apparent_encoding if r.encoding in (None, "ISO-8859-1") else r.encoding
        final = r.url
        soup = BeautifulSoup(r.text, "lxml")
        title = soup.title.get_text(strip=True) if soup.title else ""
        for t in soup(["script", "style", "noscript", "svg"]):
            t.decompose()
        text = soup.get_text("\n", strip=True)
        links = [(a.get_text(strip=True)[:60], urljoin(final, a["href"]))
                 for a in soup.select("a[href]")][:300]
    except requests.RequestException as e:
        text = ""
        err = str(e)
    if len(text) < 600:
        try:
            out = subprocess.run(["node", str(RENDER_JS), url], capture_output=True,
                                 text=True, timeout=60)
            if out.returncode == 0:
                d = json.loads(out.stdout)
                final, title, text, links = d["url"], d["title"], d["text"], d["links"]
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
    return final, title, text, links


SCHEMA = {
    "type": "object",
    "properties": {
        "is_campaign": {"type": "boolean", "description": "プレゼント/懸賞の応募ページまたは告知か"},
        "is_open": {"type": "boolean", "description": "今日時点で応募受付中か"},
        "organizer": {"type": "string"},
        "organizer_type": {"type": "string", "enum": ["企業", "自治体・団体", "メディア", "懸賞まとめサイト", "個人", "不明"], "description": "ページの運営者。他社の懸賞を紹介・一覧化しているだけのサイトは懸賞まとめサイト"},
        "title": {"type": "string"},
        "prizes": {"type": "string", "description": "賞品と当選数の要約（60字以内）"},
        "total_winners": {"type": "integer", "description": "総当選数。不明は0"},
        "top_prize_value_yen": {"type": "integer", "description": "最上位賞品の推定価値（円）。不明は0"},
        "start_date": {"type": "string", "description": "YYYY-MM-DD。不明は空"},
        "deadline": {"type": "string", "description": "YYYY-MM-DD。不明は空"},
        "entry_method": {"type": "string", "enum": [
            "Webフォーム", "アンケート", "クイズ", "会員登録・ログイン", "SNSフォロー・リポスト",
            "SNS投稿", "LINE", "レシート・購入", "ハガキ", "アプリ", "作品投稿（俳句・作文・写真・デザイン等の公募）", "その他"]},
        "sns_platform": {"type": "string", "description": "SNS応募の場合の媒体。なければ空"},
        "requires_purchase": {"type": "boolean"},
        "requires_membership": {"type": "boolean", "description": "会員登録やログインが必要か"},
        "age_20_plus": {"type": "boolean", "description": "20歳以上限定（酒類など）"},
        "auto_entry_prohibited": {"type": "boolean", "description": "規約で機械的・自動応募を禁止しているか"},
        "entry_url": {"type": "string", "description": "応募フォームまたは公式キャンペーンページのURL"},
        "official_url": {"type": "string", "description": "主催者公式のキャンペーンページURL"},
        "red_flags": {"type": "string", "description": "詐欺・不審な点。なければ空"},
        "note": {"type": "string", "description": "応募条件など補足（60字以内）"},
        "next_link": {"type": "string", "description": "このページがトップ/一覧/告知で、検索メモの懸賞の詳細や応募ページが別にある場合、リンク一覧からその最有力URL。不要なら空"},
    },
    "required": ["is_campaign", "is_open", "organizer", "organizer_type", "title", "prizes",
                 "total_winners", "top_prize_value_yen", "deadline", "entry_method",
                 "requires_purchase", "requires_membership", "age_20_plus",
                 "auto_entry_prohibited", "entry_url", "official_url", "red_flags", "next_link"],
}


def extract(lead, _depth=0):
    r = _extract_once(lead)
    nl = (r.get("info") or {}).get("next_link", "")
    if (_depth == 0 and r["status"] == "ok" and nl.startswith("http")
            and canonical(nl) != canonical(r["info"]["page_url"])
            and not (r["info"]["is_campaign"] and r["info"]["is_open"] and r["info"].get("deadline"))):
        r2 = extract({**lead, "url": nl}, _depth=1)
        if r2["status"] == "ok" and r2["info"]["is_campaign"]:
            r2["via"] = lead["url"]
            return r2
    return r


def _extract_once(lead):
    url = lead["url"]
    final, title, text, links = fetch(url)
    if len(text) < 100:
        return {"lead": lead, "status": "fetch_failed"}
    link_lines = "\n".join(f"- {t} -> {h}" for t, h in links
                           if re.search(r"応募|campaign|cp|entry|form|キャンペーン|enq|present|プレゼント|クイズ|quiz|当たる|抽選", t + h, re.I))[:6000]
    prompt = f"""今日は{dt.date.today().isoformat()}です。以下のWebページを読み、プレゼントキャンペーン（懸賞）の情報を抽出してください。
ページがプレスリリースの場合は、そこで告知されているキャンペーンについて答え、応募先URLをリンク一覧から選んでください。
推測できない項目は空文字または0にしてください。URLはページ内に実在するものだけを使ってください。

検索時のメモ（参考。ページ本文に書かれていない情報は採用しないこと）: {lead.get('hint', '')}
URL: {final}
タイトル: {title}

--- 応募関連リンク ---
{link_lines}

--- 本文 ---
{text[:config.PAGE_TEXT_LIMIT]}"""
    try:
        info = llm.extract_json(prompt, SCHEMA)
    except RuntimeError as e:
        return {"lead": lead, "status": "extract_failed", "error": str(e)}
    info["page_url"] = final
    return {"lead": lead, "status": "ok", "info": info}
