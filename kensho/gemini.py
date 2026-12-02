"""Gemini API の薄いラッパー。"""
import json
import time
import requests
from . import config


def generate(model, prompt, *, search=False, schema=None, timeout=180, retries=3, usage_cb=None):
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if search:
        body["tools"] = [{"google_search": {}}]
        body["generationConfig"] = {"thinkingConfig": {"thinkingLevel": config.SEARCH_THINKING}}
    if schema:
        body["generationConfig"] = {
            "responseMimeType": "application/json",
            "responseSchema": schema,
        }
    url = f"{config.GEMINI_BASE}/{model}:generateContent"
    headers = {"x-goog-api-key": config.GEMINI_KEY, "Content-Type": "application/json"}
    last = None
    for i in range(retries):
        try:
            r = requests.post(url, headers=headers, json=body, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(5 * (i + 1))
                continue
            if r.status_code in (400, 401, 402, 403):
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:150]}")
            r.raise_for_status()
            d = r.json()
            u = d.get("usageMetadata", {})
            from . import llm
            (usage_cb or llm.record)(model, u.get("promptTokenCount", 0),
                                     u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0))
            parts = d["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
            return json.loads(text) if schema else text
        except (requests.RequestException, KeyError, json.JSONDecodeError) as e:
            last = repr(e)
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"Gemini call failed: {last}")
