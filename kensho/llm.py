"""抽出用 LLM の切り替え層（Claude / Gemini）と使用量の集計。

KENSHO_LLM=claude（既定）なら Claude API、gemini なら Gemini API を使う。
"""
import copy
import json
import os
import threading
from . import config, gemini

PROVIDER = os.environ.get("KENSHO_LLM", "claude")
CLAUDE_MODEL = os.environ.get("KENSHO_CLAUDE_MODEL", "claude-haiku-5-5")
CLAUDE_EFFORT = os.environ.get("KENSHO_CLAUDE_EFFORT", "low")

# 料金（USD / 100万トークン）。日報の概算表示用
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "gemini-3.5-flash": (1.50, 9.00),
}

_lock = threading.Lock()
USAGE = {}  # model -> {"calls", "in", "out"}


def record(model, tin, tout):
    with _lock:
        u = USAGE.setdefault(model, {"calls": 0, "in": 0, "out": 0})
        u["calls"] += 1
        u["in"] += tin or 0
        u["out"] += tout or 0


SEARCHES = {"count": 0}


def record_searches(n):
    with _lock:
        SEARCHES["count"] += n


def cost_usd(usage=None):
    total = 0.0 if usage else SEARCHES["count"] * 0.01
    for m, u in (usage or USAGE).items():
        pin, pout = PRICES.get(m, (0, 0))
        total += u["in"] / 1e6 * pin + u["out"] / 1e6 * pout
    return total


def _strict(schema):
    """Claude の構造化出力用：全オブジェクトに additionalProperties=false、全項目 required。"""
    s = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(s)
    return s


_client = None


def _claude():
    global _client
    if _client is None:
        import anthropic
        key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("GEO_ANTHROPIC_API_KEY")
        _client = anthropic.Anthropic(api_key=key, max_retries=4)
    return _client


def extract_json(prompt, schema):
    if PROVIDER == "gemini":
        return gemini.generate(config.EXTRACT_MODEL, prompt, schema=schema, usage_cb=record)
    import anthropic
    try:
        r = _claude().messages.create(
            model=CLAUDE_MODEL,
            max_tokens=4000,
            output_config={"effort": CLAUDE_EFFORT,
                           "format": {"type": "json_schema", "schema": _strict(schema)}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Claude API {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError(f"Claude API connection: {e}") from e
    record(CLAUDE_MODEL, r.usage.input_tokens, r.usage.output_tokens)
    if r.stop_reason == "refusal":
        raise RuntimeError("Claude refused")
    text = next((b.text for b in r.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"bad JSON ({r.stop_reason})") from e


# ---- 予算台帳（data/usage.jsonl に1行1記録） ----
def log_usage(phase, usd, today=None):
    import datetime as dt
    today = today or dt.date.today()
    with config.USAGE_LOG.open("a") as f:
        f.write(json.dumps({"date": today.isoformat(), "phase": phase, "usd": round(usd, 4)}) + "\n")


def spent(today=None):
    """(本日の合計USD, 今月の合計USD)"""
    import datetime as dt
    today = today or dt.date.today()
    d = m = 0.0
    if config.USAGE_LOG.exists():
        for line in config.USAGE_LOG.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r["date"][:7] == today.isoformat()[:7]:
                m += r["usd"]
                if r["date"] == today.isoformat():
                    d += r["usd"]
    return d, m
