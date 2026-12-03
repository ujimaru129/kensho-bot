"""懸賞まとめサイトを「情報源」として読む（応募先にはしない）。

- Lucky Dip!（lucky.jp）: WEB応募のみの一覧。各懸賞の「応募ページ」リンク（rdou.php）が企業の応募ページへ転送される
- 懸賞天晴（appare.com）: 簡単・クイズ・アンケート・新着の各カテゴリ。リンクは公式ページへ 302 転送
- 懸賞当確（ken-kaku.com）: 新着オープン懸賞。公式ページへの直リンクあり

いずれも 1日1回・1秒に1リクエストまで。ログイン必須・SNS・アプリ・はがき等は一覧の分類で先に落とす。
返すリードの URL は転送後の公式ページ（まとめサイト自体の URL は返さない）。
"""
import re
import time
import html as H
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from . import config

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
INTERVAL = 1.0
# 一覧の分類・説明にこれが含まれていたら対象外（自動応募できない／方針で扱わない）
SKIP_RE = re.compile(r"ログイン|会員登録|フォロー|リポスト|いいね|友だち追加|LINE|アプリ|ポイントを貯め|はがき|ハガキ|レシート|"
                     r"バーコード|応募券|クローズド|公募|投稿|コンテスト|川柳|SNS|Instagram|X\(Twitter\)|購入")
SNS_HOST_RE = re.compile(r"(^|\.)(x|twitter|instagram|facebook|line|tiktok|youtube|threads)\.(com|me|net)$")

_last = [0.0]


def _get(url, **kw):
    wait = INTERVAL - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    return requests.get(url, headers={"User-Agent": UA}, timeout=30, **kw)


def _text(resp):
    m = re.search(rb'charset=["\']?([\w-]+)', resp.content[:3000])
    enc = m.group(1).decode() if m else (resp.encoding or "utf-8")
    return resp.content.decode(enc, "replace")


def _resolve(url):
    """まとめサイトの転送リンクを公式ページの URL にする。"""
    try:
        r = _get(url, allow_redirects=False)
        loc = r.headers.get("Location")
        if loc:
            return urljoin(url, loc)
        m = re.search(r'http-equiv=["\']?refresh[^>]*url=([^"\'>\s]+)', _text(r), re.I)
        if m:
            return urljoin(url, H.unescape(m.group(1)))
    except requests.RequestException as e:
        print(f"[portal] 転送先の取得失敗 {url}: {e}")
    return None


def _ok_url(u):
    if not u or not u.startswith("http"):
        return False
    host = re.sub(r"^www\.", "", re.sub(r"^https?://([^/]+).*", r"\1", u).lower())
    return not SNS_HOST_RE.search(host) and not any(host == d or host.endswith("." + d) for d in config.AGGREGATOR_DOMAINS)


def lucky(pages=4):
    leads, seen_oid = [], set()
    for start in range(0, pages * 10, 10):
        url = f"https://lucky.jp/search.cgi?on=&sd=&cg=&os=&sh=&oh=&sc=&nz=&st=&key=web&startpage={start}&endpage=20"
        try:
            t = _text(_get(url))
        except requests.RequestException as e:
            print(f"[lucky] {e}")
            break
        blocks = re.split(r'<img src=new-n\.gif>|<TR><TD background="sen4\.gif"', t)
        n = 0
        for b in blocks:
            m = re.search(r'<a href=rdou\.php\?oid=(\d+)[^>]*>\s*([^<]+)</A>', b, re.I)
            if not m:
                continue
            oid, title = m.group(1), H.unescape(m.group(2)).strip()
            if oid in seen_oid:
                continue
            seen_oid.add(oid)
            body = re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", b)))
            diff = re.search(r'alt="応募難易度(\d)"', b)
            if diff and int(diff.group(1)) >= 4:
                continue
            if SKIP_RE.search(title) or re.search(r"\| (会員登録|ゲーム|メルマガ登録) \|", body):
                continue
            off = _resolve(f"https://lucky.jp/rdou.php?oid={oid}")
            if not _ok_url(off):
                continue
            leads.append({"url": off, "source": "Lucky Dip!", "hint": body[:300]})
            n += 1
        if not n and start:
            break
    print(f"[lucky] {len(leads)}件")
    return leads


APPARE_CATS = ["1kantan", "1quiz", "1anketo", "1new"]


def appare():
    leads, seen = [], set()
    for cat in APPARE_CATS:
        try:
            t = _text(_get(f"https://www.appare.com/sp/search-category.cgi?mode={cat}"))
        except requests.RequestException as e:
            print(f"[appare] {cat}: {e}")
            continue
        for b in re.split(r'<font color="#000080">ID:', t)[1:]:
            m = re.search(r'search-category\.cgi\?links=(\d+)"[^>]*>([^<]+)</a>', b)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            body = re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", b)))
            tags = re.search(r"［([^］]*)］", body)
            tags = tags.group(1) if tags else ""
            if "WEB応募" not in tags or SKIP_RE.search(tags):
                continue
            off = _resolve(f"https://www.appare.com/sp/search-category.cgi?links={m.group(1)}")
            if not _ok_url(off):
                continue
            leads.append({"url": off, "source": "懸賞天晴", "hint": body[:300]})
    print(f"[appare] {len(leads)}件")
    return leads


def kenkaku(pages=7):
    leads = []
    for p in range(pages):
        pid = "102000000" if p == 0 else f"10200000{p}0"
        try:
            t = _text(_get(f"https://www.ken-kaku.com/cgi-bin/present/present.cgi?id={pid}"))
        except requests.RequestException as e:
            print(f"[ken-kaku] {e}")
            break
        soup = BeautifulSoup(t, "lxml")
        boxes = soup.select("div.pre_box")
        if not boxes:
            break
        for box in boxes:
            alts = " ".join(i.get("alt", "") for i in box.select(".cate_2 img"))
            a = box.select_one("p.oubo a[href]")
            if not a or SKIP_RE.search(alts):
                continue
            off = a["href"]
            if not _ok_url(off):
                continue
            hint = box.get_text(" ", strip=True)
            leads.append({"url": off, "source": "懸賞当確", "hint": re.sub(r"\s+", " ", hint)[:300]})
    print(f"[ken-kaku] {len(leads)}件")
    return leads


def collect():
    out = []
    for f in (lucky, appare, kenkaku):
        try:
            out += f()
        except Exception as e:  # 1サイトの失敗で全体を止めない
            print(f"[portal] {f.__name__} 失敗: {e}")
    return out
