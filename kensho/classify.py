"""判定・スコアリング・重複排除。"""
import math
import re
import datetime as dt
from .verify import canonical, domain_in

SNS_DOMAINS = {"x.com", "twitter.com", "instagram.com", "facebook.com", "tiktok.com",
               "threads.net", "line.me", "youtube.com"}

AUTO = "自動応募候補"
WEB_MANUAL = "Web・手動応募"
MEMBER = "会員登録が必要"
SNS = "企業公式SNS・手動"
EXCLUDED = "除外"

SNS_METHODS = {"SNSフォロー・リポスト", "SNS投稿", "LINE"}
FORM_METHODS = {"Webフォーム", "アンケート", "クイズ"}


def parse_date(s):
    try:
        return dt.date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def classify(info, today=None):
    """(bucket, reason) を返す。"""
    today = today or dt.date.today()
    if not info.get("is_campaign"):
        return EXCLUDED, "懸賞ではない"
    dl = parse_date(info.get("deadline"))
    if dl and dl < today:
        return EXCLUDED, "締切済み"
    if not info.get("is_open"):
        return EXCLUDED, "受付中でない"
    if info.get("organizer_type") in ("個人", "不明", "懸賞まとめサイト"):
        return EXCLUDED, f"主催者が{info.get('organizer_type')}"
    if info.get("red_flags"):
        return EXCLUDED, "不審点: " + info["red_flags"][:40]
    if info.get("requires_purchase") or info.get("entry_method") == "レシート・購入":
        return EXCLUDED, "購入が必要"
    m = info.get("entry_method")
    if m in ("ハガキ", "アプリ"):
        return EXCLUDED, f"{m}応募"
    if m and m.startswith("作品投稿"):
        return EXCLUDED, "作品公募"
    urls = [info.get(k) or "" for k in ("entry_url", "official_url", "page_url")]
    if m in SNS_METHODS or any(domain_in(u, SNS_DOMAINS) for u in urls if u):
        return SNS, ""
    if info.get("requires_membership") or m == "会員登録・ログイン":
        return MEMBER, ""
    if info.get("auto_entry_prohibited"):
        return WEB_MANUAL, "規約で自動応募禁止"
    if m in FORM_METHODS:
        return AUTO, ""
    return WEB_MANUAL, ""


def score(info):
    """期待値の目安：当選数 × 賞品価値 の対数。0〜10程度。"""
    w = max(1, min(info.get("total_winners") or 1, 5000))
    v = max(500, info.get("top_prize_value_yen") or 0)
    s = math.log10(w * v)
    if info.get("entry_method") in SNS_METHODS:
        s -= 0.3
    return round(s, 2)


def _norm(s):
    return re.sub(r"[\s　「」『』【】!！?？・]", "", s or "").lower()


def dedupe(items):
    """URL と（主催者＋タイトル）で重複をまとめる。"""
    out, seen = [], set()
    for it in items:
        info = it["info"]
        keys = {canonical(u) for u in (info.get("entry_url"), info.get("official_url"),
                                         info.get("page_url")) if u and u.startswith("http")}
        keys.add("t:" + _norm(info.get("organizer")) + _norm(info.get("title"))[:30])
        if keys & seen:
            continue
        seen |= keys
        it["key"] = canonical(info.get("official_url") or info.get("entry_url") or info["page_url"])
        out.append(it)
    return out


# 応募済み・処理済みとみなす apply ステータス（再抽出・再検索しない）
PROCESSED = {"success", "unverified", "captcha", "login_required", "closed", "not_applicable"}


def processed_urls(seen):
    """処理済み懸賞に結びつく正規化URLの集合。"""
    out = set()
    for key, rec in seen.items():
        if (rec.get("apply") or {}).get("status") not in PROCESSED:
            continue
        out.add(canonical(key))
        out.update(canonical(u) for u in rec.get("lead_urls", []))
        info = rec.get("info", {})
        for k in ("entry_url", "official_url", "page_url"):
            u = info.get(k)
            if u and u.startswith("http"):
                out.add(canonical(u))
    return out


def _norm_text(t):
    return re.sub(r"[\s　「」『』【】()（）・、。,.!！?？〜~\-－ー]", "", (t or "")).lower()


def identity(rec):
    """同じ懸賞を見分けるための (主催者, タイトル) の正規化キー。"""
    info = rec.get("info", {})
    org, title = _norm_text(info.get("organizer")), _norm_text(info.get("title"))
    return (org, title) if org and title else None


def processed_identities(seen):
    return {identity(r) for r in seen.values()
            if (r.get("apply") or {}).get("status") in PROCESSED and identity(r)}


def applied_summary(seen, today=None, limit=40):
    """検索プロンプトに渡す「応募済み（受付中）」の主催者・タイトル一覧。"""
    today = today or dt.date.today()
    rows = []
    for rec in seen.values():
        if (rec.get("apply") or {}).get("status") not in ("success", "unverified"):
            continue
        info = rec.get("info", {})
        d = parse_date(info.get("deadline"))
        if d and d < today:
            continue
        rows.append(f"- {info.get('organizer', '')}：{(info.get('title') or info.get('prizes') or '')[:40]}")
    return "\n".join(rows[:limit])
