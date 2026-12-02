"""懸賞bot：収集 → 検証 → 判定 → 日報。

使い方: python3 run.py [--limit N] [--no-search] [--no-prtimes]
"""
import argparse
import json
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from kensho import config, sources, verify, classify as C, report


def load_seen():
    if config.SEEN_PATH.exists():
        return json.loads(config.SEEN_PATH.read_text())
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="検証するリード数の上限（テスト用）")
    ap.add_argument("--no-search", action="store_true")
    ap.add_argument("--no-prtimes", action="store_true")
    args = ap.parse_args()
    today = dt.date.today()
    seen = load_seen()

    leads = []
    if not args.no_search:
        leads += sources.web_search()
    if not args.no_prtimes:
        leads += sources.prtimes()
    # URL 重複・取得禁止ドメインを除く
    uniq, skipped = {}, 0
    for l in leads:
        if verify.domain_in(l["url"], config.BLOCKED_DOMAINS | config.AGGREGATOR_DOMAINS):
            skipped += 1
            continue
        uniq.setdefault(verify.canonical(l["url"]), l)
    leads = list(uniq.values())
    if args.limit:
        leads = leads[: args.limit]
    print(f"[run] 検証対象 {len(leads)}件（まとめサイト等スキップ {skipped}件）")

    with ThreadPoolExecutor(max_workers=config.MAX_WORKERS) as ex:
        results = list(ex.map(verify.extract, leads))
    ok = [r for r in results if r["status"] == "ok"]
    for r in ok:
        r["bucket"], r["reason"] = C.classify(r["info"], today)
        r["score"] = C.score(r["info"])
    items = C.dedupe(ok)
    valid = [it for it in items if it["bucket"] != C.EXCLUDED]
    for it in valid:
        it["is_new"] = it["key"] not in seen
        prev = seen.get(it["key"], {})
        seen[it["key"]] = {"first_seen": prev.get("first_seen", today.isoformat()),
                           "last_seen": today.isoformat(), "bucket": it["bucket"],
                           "info": it["info"]}

    stats = {"leads": len(leads) + skipped, "ok": len(ok), "valid": len(valid),
             "new": sum(it["is_new"] for it in valid)}
    md = report.build(items, stats, today)
    config.REPORT_DIR.mkdir(exist_ok=True)
    config.DATA_DIR.mkdir(exist_ok=True)
    (config.REPORT_DIR / f"{today.isoformat()}.md").write_text(md)
    (config.DATA_DIR / f"raw-{today.isoformat()}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1))
    config.SEEN_PATH.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
    print(md)


if __name__ == "__main__":
    main()
