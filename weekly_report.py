"""週次レポート：日次統計・応募結果・API費用を集計して reports/weekly-YYYY-MM-DD.md に出す。

使い方: python3 weekly_report.py [--days 7]
"""
import argparse
import json
import collections
import datetime as dt
from kensho import config


def load_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    today = dt.date.today()
    start = today - dt.timedelta(days=args.days - 1)
    inrange = lambda d: start.isoformat() <= d <= today.isoformat()

    stats = [r for r in load_jsonl(config.DATA_DIR / "daily_stats.jsonl") if inrange(r["date"])]
    entries = [r for r in load_jsonl(config.DATA_DIR / "entries.jsonl") if inrange(r["date"])]
    usage = [r for r in load_jsonl(config.USAGE_LOG) if inrange(r["date"])]

    L = [f"# 懸賞bot 週次レポート（{start} 〜 {today}）", ""]
    L += ["## 新着の推移（検索の頻度を決める材料）", "",
          "| 日付 | 収集 | 有効 | 新着 | うち自動応募候補 | 応募・処理済みスキップ |",
          "|---|---|---|---|---|---|"]
    for r in stats:
        b = r.get("buckets", {})
        L.append(f"| {r['date']} | {r['leads']} | {r['valid']} | {r['new']} | "
                 f"{b.get('自動応募候補', '-')} | {r.get('skipped_done', '-')} |")
    if stats:
        news = [r["new"] for r in stats]
        L += ["", f"新着の平均 {sum(news)/len(news):.1f}件/日（最小 {min(news)}、最大 {max(news)}）"]

    L += ["", "## 自動応募の結果", ""]
    c = collections.Counter(e["status"] for e in entries)
    total = sum(c.values())
    label = {"success": "応募完了", "unverified": "要確認", "captcha": "CAPTCHA（手動）",
             "login_required": "ログイン必須（手動）", "error": "エラー", "not_applicable": "対象外", "closed": "受付終了"}
    for k, v in c.most_common():
        L.append(f"- {label.get(k, k)}: {v}件")
    if total:
        L.append(f"- 試行 {total}件中 応募完了 {c['success']}件（{c['success']/total:.0%}）")
    by_day = collections.defaultdict(collections.Counter)
    for e in entries:
        by_day[e["date"]][e["status"]] += 1
    if by_day:
        L += ["", "| 日付 | 試行 | 完了 | エラー |", "|---|---|---|---|"]
        for d in sorted(by_day):
            x = by_day[d]
            L.append(f"| {d} | {sum(x.values())} | {x['success']} | {x['error']} |")
    succ = [e for e in entries if e["status"] == "success"]
    if succ:
        L += ["", "### 応募完了した懸賞"]
        L += [f"- {e['date']} {e['organizer']}｜{e['prizes']}｜〆{e.get('deadline') or '不明'}" for e in succ]

    L += ["", "## API費用", ""]
    by = collections.defaultdict(float)
    for u in usage:
        by[(u["date"], u["phase"])] += u["usd"]
    days = sorted({d for d, _ in by})
    L += ["| 日付 | 収集 | 応募 | 合計 |", "|---|---|---|---|"]
    week = 0.0
    for d in days:
        col, app = by.get((d, "collect"), 0), by.get((d, "apply"), 0)
        other = sum(v for (dd, ph), v in by.items() if dd == d and ph not in ("collect", "apply"))
        tot = col + app + other
        week += tot
        L.append(f"| {d} | ${col:.2f} | ${app:.2f} | ${tot:.2f} |")
    month = sum(u["usd"] for u in load_jsonl(config.USAGE_LOG) if u["date"][:7] == today.isoformat()[:7])
    L += ["", f"- 期間合計 ${week:.2f}（≒{week*150:,.0f}円）、1日平均 ${week/max(1,len(days)):.2f}",
          f"- 今月累計 ${month:.2f} / 上限 ${config.MONTHLY_BUDGET_USD:.0f}（≒{month*150:,.0f}円）",
          f"- このペースの月額見込み ≒ ${week/max(1,len(days))*30:.0f}（≒{week/max(1,len(days))*30*150:,.0f}円）"]

    out = config.REPORT_DIR / f"weekly-{today.isoformat()}.md"
    out.write_text("\n".join(L) + "\n")
    print("\n".join(L))
    print(f"\nREPORT={out}")


if __name__ == "__main__":
    main()
