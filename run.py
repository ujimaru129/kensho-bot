"""懸賞bot：収集 → 検証 → 判定 → 日報。

使い方: python3 run.py [--limit N] [--no-search] [--no-prtimes]
"""
import argparse
import json
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from kensho import config, sources, portals, verify, classify as C, report, llm


def load_seen():
    if config.SEEN_PATH.exists():
        return json.loads(config.SEEN_PATH.read_text())
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="検証するリード数の上限（テスト用）")
    ap.add_argument("--no-search", action="store_true")
    ap.add_argument("--no-prtimes", action="store_true")
    ap.add_argument("--no-portals", action="store_true")
    ap.add_argument("--search", action="store_true", help="検索曜日でなくてもAIのWeb検索をする")
    args = ap.parse_args()
    today = dt.date.today()
    seen = load_seen()

    leads = []
    search_day = args.search or today.weekday() in config.SEARCH_WEEKDAYS
    if not args.no_search and search_day:
        sources.EXCLUDE_HINT = C.applied_summary(seen, today)
        leads += sources.web_search()
    elif not args.no_search:
        print("[run] 本日はAI検索なし（検索曜日:", config.SEARCH_WEEKDAYS, "）")
    if not args.no_portals:
        leads += portals.collect()
    if not args.no_prtimes:
        leads += sources.prtimes()
    # URL 重複・取得禁止ドメインを除く
    uniq, skipped = {}, 0
    for l in leads:
        if verify.domain_in(l["url"], config.BLOCKED_DOMAINS | config.AGGREGATOR_DOMAINS):
            skipped += 1
            continue
        uniq.setdefault(verify.canonical(l["url"]), l)
    # 応募済み・処理済み（CAPTCHA/ログイン必須/対象外など）の懸賞は再抽出しない
    done_urls = C.processed_urls(seen)
    before = len(uniq)
    uniq = {k: l for k, l in uniq.items() if k not in done_urls}
    already = before - len(uniq)
    # 最近確認済みのリードは再抽出しない
    checked = json.loads(config.CHECKED_PATH.read_text()) if config.CHECKED_PATH.exists() else {}
    fresh = {}
    recent = 0
    for k, l in uniq.items():
        last = checked.get(k)
        if last and (today - dt.date.fromisoformat(last)).days < config.RECHECK_DAYS:
            recent += 1
            continue
        fresh[k] = l
    uniq = fresh
    leads = list(uniq.values())
    if args.limit:
        leads = leads[: args.limit]
    print(f"[run] 検証対象 {len(leads)}件（まとめサイト等スキップ {skipped}件、応募・処理済みスキップ {already}件、確認済みスキップ {recent}件）")

    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as ex:
        results = list(ex.map(verify.extract, leads))
    for l, r in zip(leads, results):
        if r["status"] == "ok":
            checked[verify.canonical(l["url"])] = today.isoformat()
    config.CHECKED_PATH.write_text(json.dumps(checked, ensure_ascii=False, indent=0))
    ok = [r for r in results if r["status"] == "ok"]
    for r in ok:
        r["bucket"], r["reason"] = C.classify(r["info"], today)
        r["score"] = C.score(r["info"])
    items = C.dedupe(ok)
    valid = [it for it in items if it["bucket"] != C.EXCLUDED]
    for it in valid:
        it["is_new"] = it["key"] not in seen
        prev = seen.get(it["key"], {})
        rec = dict(prev)  # apply（応募記録）などの既存フィールドを必ず保持する
        rec.update({"first_seen": prev.get("first_seen", today.isoformat()),
                    "last_seen": today.isoformat(), "bucket": it["bucket"], "info": it["info"]})
        rec.setdefault("source", it["lead"].get("source"))
        lu = set(prev.get("lead_urls", [])) | {verify.canonical(it["lead"]["url"])}
        rec["lead_urls"] = sorted(lu)
        seen[it["key"]] = rec

    stats = {"leads": len(leads) + skipped + recent + already, "ok": len(ok), "valid": len(valid),
             "new": sum(it["is_new"] for it in valid)}
    with (config.DATA_DIR / "daily_stats.jsonl").open("a") as f:
        f.write(json.dumps({"date": today.isoformat(), **stats, "skipped_done": already,
                            "skipped_recent": recent,
                            "buckets": {b: sum(1 for it in valid if it["bucket"] == b and it["is_new"])
                                        for b in (C.AUTO, C.WEB_MANUAL, C.MEMBER, C.SNS)}},
                           ensure_ascii=False) + "\n")
    md = report.build(items, stats, today)
    md += "\n\n## API使用量（収集・判定）\n" + "\n".join(
        f"- {m}: {u['calls']}回 / 入力{u['in']:,} / 出力{u['out']:,} tokens" for m, u in llm.USAGE.items())
    md += f"\n- Web検索 {llm.SEARCHES['count']}回（$0.01/回）"
    md += f"\n- 概算合計: ${llm.cost_usd():.3f}"
    llm.log_usage("collect", llm.cost_usd(), today)
    d_sp, m_sp = llm.spent(today)
    md += (f"\n- 本日累計 ${d_sp:.2f} / 上限 ${config.DAILY_BUDGET_USD:.2f}、"
           f"今月累計 ${m_sp:.2f} / 上限 ${config.MONTHLY_BUDGET_USD:.0f}（≒{m_sp*150:,.0f}円）")
    config.REPORT_DIR.mkdir(exist_ok=True)
    config.DATA_DIR.mkdir(exist_ok=True)
    (config.REPORT_DIR / f"{today.isoformat()}.md").write_text(md)
    (config.DATA_DIR / f"raw-{today.isoformat()}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1))
    config.SEEN_PATH.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
    print(md)


if __name__ == "__main__":
    main()
