"""自動応募：seen.json の「自動応募候補」のうち未応募のものに応募し、結果を記録する。

使い方: python3 apply.py [--dry-run] [--max N] [--key URL]
結果は data/entries.jsonl（個人情報は含めない）に追記し、seen.json の apply 欄を更新する。
"""
import argparse
import json
import os
import subprocess
import datetime as dt
from pathlib import Path
from kensho import config, classify as C

APPLY_JS = Path(__file__).parent / "kensho" / "apply.js"
ENTRIES = config.DATA_DIR / "entries.jsonl"
REQUIRED_ENV = ["KENSHO_SEI", "KENSHO_MEI", "KENSHO_SEI_KANA", "KENSHO_MEI_KANA", "KENSHO_EMAIL",
                "KENSHO_TEL", "KENSHO_ZIP", "KENSHO_PREF", "KENSHO_CITY", "KENSHO_ADDR1"]
# 再挑戦しない結果
FINAL = {"success", "captcha", "login_required", "closed", "not_applicable"}
MAX_TRIES = 2


def targets(seen, today, only_key=None):
    out = []
    for key, rec in seen.items():
        if only_key and key != only_key:
            continue
        info, ap = rec["info"], rec.get("apply", {})
        if rec.get("bucket") != C.AUTO and not only_key:
            continue
        if ap.get("status") in FINAL or ap.get("tries", 0) >= MAX_TRIES:
            continue
        dl = C.parse_date(info.get("deadline"))
        if dl and dl < today:
            continue
        out.append((key, rec))
    # 締切が近い順 → スコア順
    out.sort(key=lambda kr: (kr[1]["info"].get("deadline") or "9999"))
    return out


def run_one(rec, dry):
    info = rec["info"]
    t = {"url": info.get("entry_url") or info.get("official_url") or info["page_url"],
         "organizer": info.get("organizer", ""), "title": info.get("title", ""),
         "prizes": info.get("prizes", ""), "note": info.get("note", "")}
    cmd = ["node", str(APPLY_JS), json.dumps(t, ensure_ascii=False)] + (["--dry-run"] if dry else [])
    env = dict(os.environ, NODE_USE_ENV_PROXY="1", NODE_NO_WARNINGS="1")
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=240, env=env)
        return json.loads(p.stdout) if p.stdout.strip() else {"status": "error", "detail": p.stderr[-200:]}
    except subprocess.TimeoutExpired:
        return {"status": "error", "detail": "timeout"}
    except json.JSONDecodeError:
        return {"status": "error", "detail": "bad output"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="送信直前で止める（記録しない）")
    ap.add_argument("--max", type=int, default=int(os.environ.get("KENSHO_MAX_APPLY", "20")))
    ap.add_argument("--key")
    args = ap.parse_args()
    if not args.dry_run:
        missing = [k for k in REQUIRED_ENV if not os.environ.get(k)]
        if missing:
            msg = f"環境変数が未設定のため自動応募をスキップ: {', '.join(missing)}"
            print(f"[apply] {msg}")
            path = config.REPORT_DIR / f"{dt.date.today().isoformat()}.md"
            if path.exists():
                with path.open("a") as f:
                    f.write(f"\n## 自動応募\n{msg}\n")
            return
    today = dt.date.today()
    seen = json.loads(config.SEEN_PATH.read_text())
    todo = targets(seen, today, args.key)[: args.max]
    print(f"[apply] 対象 {len(todo)}件{'（dry-run）' if args.dry_run else ''}")
    results = []
    for key, rec in todo:
        r = run_one(rec, args.dry_run)
        info = rec["info"]
        row = {"date": today.isoformat(), "key": key, "organizer": info.get("organizer"),
               "prizes": info.get("prizes"), "deadline": info.get("deadline"),
               "status": r.get("status"), "detail": r.get("detail", "")[:120]}
        row_usage = r.get("usage")
        results.append({**row, "usage": row_usage})
        print(f"[apply] {row['status']:15} {row['organizer']}｜{row['prizes'][:30]}｜{row['detail'][:60]}")
        if args.dry_run:
            print("        steps:", json.dumps(r.get("steps", []), ensure_ascii=False)[:600])
            continue
        prev = rec.get("apply", {})
        rec["apply"] = {"status": row["status"], "date": row["date"], "detail": row["detail"],
                        "tries": prev.get("tries", 0) + 1}
        with ENTRIES.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        config.SEEN_PATH.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
    if not args.dry_run:
        append_report(today, results)


LABEL = {"success": "✅ 応募完了", "captcha": "🧩 CAPTCHAあり", "login_required": "🔑 ログイン・会員登録が必要",
         "closed": "受付終了", "not_applicable": "対象外", "error": "⚠️ エラー（明日再試行）"}


def append_report(today, results):
    path = config.REPORT_DIR / f"{today.isoformat()}.md"
    lines = ["", f"## 自動応募の結果（{len(results)}件）"]
    if not results:
        lines.append("本日の応募対象はありませんでした。")
    for st in ("success", "captcha", "login_required", "error", "not_applicable", "closed"):
        rows = [r for r in results if r["status"] == st]
        if not rows:
            continue
        lines.append(f"### {LABEL[st]}（{len(rows)}件）")
        if st in ("captcha", "login_required"):
            lines.append("手動で応募してください:")
        for r in rows:
            d = f"｜{r['detail']}" if st in ("error", "not_applicable") else ""
            lines.append(f"- {r['organizer']}｜{r['prizes']}｜〆{r['deadline'] or '不明'}{d}\n  {r['key']}")
    from kensho import llm
    usage = {}
    for r in results:
        u = r.get("usage") or {}
        if u.get("model"):
            t = usage.setdefault(u["model"], {"calls": 0, "in": 0, "out": 0})
            for k in ("calls", "in", "out"):
                t[k] += u.get(k, 0)
    if usage:
        lines.append("")
        lines.append("API使用量（自動応募）: " + " / ".join(
            f"{m} {u['calls']}回 入力{u['in']:,} 出力{u['out']:,}" for m, u in usage.items())
            + f" ≒ ${llm.cost_usd(usage):.3f}")
    with path.open("a") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
