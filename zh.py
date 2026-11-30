"""篩選 + 翻譯成繁體中文.

* 有 ANTHROPIC_API_KEY：用 Claude 挑出重要新聞、翻譯標題並寫一句中文摘要、給 1-5 重要度。
* 沒有：用簡單規則過濾雜訊，再用免費的 Google 翻譯接口翻譯標題（不需要金鑰）。
"""
import concurrent.futures as cf
import json
import os
import re
import sys
import urllib.parse
import urllib.request

MODEL = os.environ.get("CLAUDE_MODEL") or "claude-opus-5-5"
BATCH = 80

PROMPT = """你是美股新聞編輯。以下是一批英文新聞（JSON，每條有 id、tickers、source、title、summary）。

任務：
1. 篩選：只保留對美股投資者有實質意義的新聞，例如財報與指引、併購、監管與訴訟、重大產品或合約、管理層變動、分析師評級變動、宏觀與聯儲局、重要 SEC 公告（如 8-K）。
   丟棄：「該不該買」「三隻股票推薦」之類的清單文、廣告推廣、純股價走勢描述沒有原因的、與所列代碼無關的、內容重複的。
2. 對保留的每條：
   - title：翻譯成自然的繁體中文（台灣/香港用語），公司名可保留英文，股票代碼保留原樣。
   - summary：一句繁體中文摘要（30 字內），說明重點或對股價的可能影響；資訊不足就留空字串。
   - importance：1 到 5 的整數，5 = 可能明顯影響股價或大盤。
只輸出 JSON。

新聞：
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "keep": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "importance": {"type": "integer"},
                },
                "required": ["id", "title", "summary", "importance"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["keep"],
    "additionalProperties": False,
}


def _claude_batch(client, batch):
    payload = [{"id": i, "tickers": sorted(it["tickers"]), "source": it["source"],
                "title": it["title"], "summary": it["summary"][:200]} for i, it in batch]
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": PROMPT + json.dumps(payload, ensure_ascii=False)}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this batch")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("output hit max_tokens")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)["keep"]


def with_claude(items):
    import anthropic
    client = anthropic.Anthropic()
    indexed = list(enumerate(items))
    out = []
    for start in range(0, len(indexed), BATCH):
        batch = indexed[start:start + BATCH]
        try:
            keep = _claude_batch(client, batch)
        except (anthropic.APIError, RuntimeError, ValueError, StopIteration) as e:
            print(f"! Claude 處理失敗（第 {start // BATCH + 1} 批），改用免費翻譯: {e}", file=sys.stderr)
            out += free([it for _, it in batch])
            continue
        valid = {i for i, _ in batch}
        for k in keep:
            if k["id"] not in valid:
                continue
            it = items[k["id"]]
            it["title_zh"] = k["title"].strip() or it["title"]
            it["summary_zh"] = k["summary"].strip()
            it["importance"] = max(1, min(5, int(k["importance"])))
            out.append(it)
    return out


# ---------- 免費方案 ----------
NOISE = re.compile(
    r"(should you|is it time to|\bbuy (now|today|before)|\btop \d+|\d+ (stocks?|reasons?)\b|"
    r"millionaire|retire|dividend stocks? to|could make you|forever|motley fool|"
    r"prediction:|here'?s why|what to know|vs\.? .*: which)",
    re.I,
)


def translate(text, target="zh-TW"):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=" + target
           + "&dt=t&q=" + urllib.parse.quote(text))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    return "".join(seg[0] for seg in data[0] if seg and seg[0])


def _translate_many(titles):
    """Translate several titles in one request (newline-joined); fall back to one by one."""
    out = translate("\n".join(titles)).split("\n")
    if len(out) == len(titles):
        return [o.strip() for o in out]
    return [translate(t) for t in titles]


def free(items):
    kept = [it for it in items
            if it["source"] == "SEC EDGAR" or not (NOISE.search(it["title"]) or NOISE.search(it["publisher"]))]
    chunks = [kept[i:i + 25] for i in range(0, len(kept), 25)]
    errors = []

    def run(chunk):
        try:
            for it, zh_t in zip(chunk, _translate_many([it["title"] for it in chunk])):
                it["title_zh"] = zh_t or it["title"]
        except Exception as e:
            errors.append(repr(e))

    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(run, chunks))
    if errors:
        print(f"! 免費翻譯失敗 {len(errors)}/{len(chunks)} 批，例如: {errors[0]}", file=sys.stderr)
    for it in kept:
        it.setdefault("title_zh", it["title"])
        it.setdefault("summary_zh", "")
        it.setdefault("importance", 0)
    return kept


def process(items):
    if os.environ.get("ANTHROPIC_API_KEY"):
        print(f"用 Claude ({MODEL}) 篩選翻譯 {len(items)} 條…", file=sys.stderr)
        return with_claude(items)
    print(f"沒有 ANTHROPIC_API_KEY，用規則過濾 + 免費翻譯 {len(items)} 條…", file=sys.stderr)
    return free(items)
