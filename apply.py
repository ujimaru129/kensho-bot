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
import re
from urllib.parse import urlsplit
from kensho import config, classify as C, llm

APPLY_JS = Path(__file__).parent / "kensho" / "apply.js"
ENTRIES = config.DATA_DIR / "entries.jsonl"
REQUIRED_ENV = ["KENSHO_SEI", "KENSHO_MEI", "KENSHO_SEI_KANA", "KENSHO_MEI_KANA", "KENSHO_EMAIL",
                "KENSHO_TEL", "KENSHO_ZIP", "KENSHO_PREF", "KENSHO_CITY", "KENSHO_ADDR1"]
# 再挑戦しない結果
FINAL = {"success", "captcha", "login_required", "closed", "not_applicable", "unverified"}
EST_PER_TARGET_USD = 0.05  # 1件あたりの見込み（Sonnet、実測 約$0.02〜0.035）。予算判定に使う
MAX_TRIES = 2
MAX_RETRIES = int(os.environ.get("KENSHO_MAX_RETRIES", "5"))
FORM_URL_RE = re.compile(r"forms\.gle|docs\.google\.com/forms|/forms?/|form\.|enquete|questant|entry|apply|oubo|quiz|regist|smp\.ne\.jp|hsforms|qualtrics|cmsform", re.I)


def targets(seen, today, only_key=None):
    out = []
    done_urls, done_ids = C.processed_urls(seen), C.processed_identities(seen)
    picked_urls, picked_ids = set(), set()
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
        # 同じ懸賞を別URL（www有無・告知ページとフォーム等）で二重応募しない
        urls = {C.canonical(key)} | {C.canonical(u) for u in (info.get("entry_url"), info.get("official_url"), info.get("page_url")) if u and u.startswith("http")}
        ident = C.identity(rec)
        if (urls & (done_urls | picked_urls)) or (ident and ident in (done_ids | picked_ids)):
            continue
        picked_urls |= urls
        if ident:
            picked_ids.add(ident)
        out.append((key, rec))
    # 7日以内に締切のものを優先し、その中はスコアの高い順
    def key(kr):
        info = kr[1]["info"]
        url = info.get("entry_url") or info.get("official_url") or info.get("page_url") or ""
        path = urlsplit(url).path.rstrip("/")
        if FORM_URL_RE.search(url) or kr[1].get("source") == "Lucky Dip!":
            tier = 0          # フォームらしいURL（forms.gle, /form, enquete, entry, quiz 等）を最優先
        elif not path:
            tier = 2          # サイトのトップページは最後
        else:
            tier = 1
        dl = C.parse_date(info.get("deadline"))
        soon = 0 if dl and (dl - today).days <= 7 else 1
        tried = 1 if kr[1].get("apply") else 0   # 新着（未試行）を再試行より先に
        return (tried, tier, soon, -C.score(info))
    out.sort(key=key)
    # 再試行は1回の実行で MAX_RETRIES 件まで（枠が再試行で埋まらないように）
    fresh = [kr for kr in out if not kr[1].get("apply")]
    retry = [kr for kr in out if kr[1].get("apply")][:MAX_RETRIES]
    return fresh + retry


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
    from kensho import llm
    day0, month0 = llm.spent(today)
    apply_cost = 0.0
    stopped = ""
    for key, rec in todo:
        if not args.dry_run:
            if day0 + apply_cost + EST_PER_TARGET_USD > config.DAILY_BUDGET_USD:
                stopped = f"本日の予算上限（${config.DAILY_BUDGET_USD:.2f}）に達したため残りは明日以降"
                break
            if month0 + apply_cost + EST_PER_TARGET_USD > config.MONTHLY_BUDGET_USD:
                stopped = f"今月の予算上限（${config.MONTHLY_BUDGET_USD:.0f}）に達したため停止"
                break
        r = run_one(rec, args.dry_run)
        u = r.get("usage") or {}
        if u.get("model"):
            apply_cost += llm.cost_usd({u["model"]: u})
        info = rec["info"]
        row = {"date": today.isoformat(), "key": key, "organizer": info.get("organizer"),
               "prizes": info.get("prizes"), "deadline": info.get("deadline"),
               "status": r.get("status"), "detail": r.get("detail", "")[:200],
               "steps": [{k: s.get(k) for k in ("step", "page_type", "reason", "n_actions", "warn") if s.get(k)} for s in r.get("steps", [])]}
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
    if stopped:
        print(f"[apply] {stopped}")
    if args.dry_run:
        print(f"[apply] dry-run 費用 ${apply_cost:.3f}")
    else:
        llm.log_usage("apply", apply_cost, today)
        append_report(today, results, stopped)


LABEL = {"unverified": "❓ 送信前から完了表示（応募済みか確認してください）", "success": "✅ 応募完了", "captcha": "🧩 CAPTCHAあり", "login_required": "🔑 ログイン・会員登録が必要",
         "closed": "受付終了", "not_applicable": "対象外", "error": "⚠️ エラー（明日再試行）"}


def append_report(today, results, stopped=""):
    path = config.REPORT_DIR / f"{today.isoformat()}.md"
    lines = ["", f"## 自動応募の結果（{len(results)}件）"]
    if not results:
        lines.append("本日の応募対象はありませんでした。")
    if stopped:
        lines.append(f"※ {stopped}")
    for st in ("success", "unverified", "captcha", "login_required", "error", "not_applicable", "closed"):
        rows = [r for r in results if r["status"] == st]
        if not rows:
            continue
        lines.append(f"### {LABEL[st]}（{len(rows)}件）")
        if st in ("captcha", "login_required"):
            lines.append("手動で応募してください:")
        for r in rows:
            d = f"｜{r['detail']}" if st in ("error", "not_applicable") else ""
            lines.append(f"- {r['organizer']}｜{r['prizes']}｜〆{r['deadline'] or '不明'}{d}\n  {r['key']}")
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
        d_sp, m_sp = llm.spent(today)
        lines.append(f"本日累計 ${d_sp:.2f} / 上限 ${config.DAILY_BUDGET_USD:.2f}、今月累計 ${m_sp:.2f} / 上限 ${config.MONTHLY_BUDGET_USD:.0f}（≒{m_sp*150:,.0f}円）")
    with path.open("a") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
