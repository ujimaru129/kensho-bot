"""日報（Markdown）の生成。"""
import datetime as dt
from . import classify as C


def _line(it):
    i = it["info"]
    url = i.get("entry_url") or i.get("official_url") or i["page_url"]
    dl = i.get("deadline") or "締切不明"
    new = "🆕 " if it.get("is_new") else ""
    extra = []
    if i.get("age_20_plus"):
        extra.append("20歳以上")
    if i.get("sns_platform"):
        extra.append(i["sns_platform"])
    if it.get("reason"):
        extra.append(it["reason"])
    ex = f"（{' / '.join(extra)}）" if extra else ""
    return (f"- {new}**{i.get('organizer','')}**｜{i.get('prizes','')}｜〆{dl}｜"
            f"スコア{it['score']}{ex}\n  {url}")


def build(items, stats, today=None):
    today = today or dt.date.today()
    buckets = {}
    for it in items:
        buckets.setdefault(it["bucket"], []).append(it)
    lines = [f"# 懸賞日報 {today.isoformat()}", ""]
    lines.append("収集 {leads}件 → 取得成功 {ok}件 → 有効 {valid}件（新着 {new}件）".format(**stats))
    lines.append("")
    for b in (C.AUTO, C.WEB_MANUAL, C.MEMBER, C.SNS):
        lst = buckets.get(b, [])
        if not lst:
            continue
        lst.sort(key=lambda x: (-x["score"], x["info"].get("deadline") or "9999"))
        lines.append(f"## {b}（{len(lst)}件）")
        lines += [_line(it) for it in lst]
        lines.append("")
    # 締切が近いもの
    soon = [it for it in items if it["bucket"] != C.EXCLUDED
            and (d := C.parse_date(it["info"].get("deadline"))) and (d - today).days <= 3]
    if soon:
        lines.append("## ⏰ 3日以内に締切")
        lines += [f"- {it['info'].get('organizer')}｜{it['info'].get('prizes')}｜〆{it['info'].get('deadline')}"
                  for it in sorted(soon, key=lambda x: x["info"]["deadline"])]
        lines.append("")
    ex = buckets.get(C.EXCLUDED, [])
    if ex:
        reasons = {}
        for it in ex:
            r = it["reason"].split(":")[0]
            reasons[r] = reasons.get(r, 0) + 1
        lines.append(f"## 除外 {len(ex)}件")
        lines.append("、".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])))
    return "\n".join(lines)
