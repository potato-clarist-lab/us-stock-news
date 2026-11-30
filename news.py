#!/usr/bin/env python3
"""美股消息收集器 MVP — US stock news collector.

Only uses the Python standard library (3.9+). Sources:
  * Yahoo Finance RSS   (per ticker)
  * Google News RSS     (per ticker, or general market)
  * SEC EDGAR filings   (8-K / 10-Q / 10-K etc. per ticker, Atom feed)

Usage:
  python news.py                      # general US market news
  python news.py AAPL NVDA TSLA       # news for tickers
  python news.py AAPL --hours 48 --html news.html --open
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import email.utils
import html
import re
import sys
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path

# SEC asks automated clients to identify themselves. Change this to your own contact.
# In GitHub Actions, set the repository secret SEC_CONTACT to your email.
import os
USER_AGENT = f"us-stock-news-mvp/0.1 (contact: {os.environ.get('SEC_CONTACT') or 'you@example.com'})"
TIMEOUT = 15


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)  # RSS (RFC 822)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))  # Atom (ISO 8601)
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def strip_ns(tag):
    return tag.rsplit("}", 1)[-1]


def parse_feed(data, source, ticker):
    """Parse RSS 2.0 or Atom into a list of dicts."""
    root = ET.fromstring(data)
    items = []
    for el in root.iter():
        name = strip_ns(el.tag)
        if name not in ("item", "entry"):
            continue
        f = {}
        for child in el:
            cn = strip_ns(child.tag)
            if cn == "link":
                f["link"] = child.get("href") or (child.text or "")
            elif cn in ("title", "pubDate", "published", "updated", "description", "summary"):
                f.setdefault(cn, (child.text or "").strip())
            elif cn == "source":
                f["publisher"] = (child.text or "").strip()
        title = html.unescape(f.get("title", "")).strip()
        if not title:
            continue
        publisher = f.get("publisher", "")
        # Google News titles look like "Headline - Publisher"
        if source == "Google News" and " - " in title:
            head, _, pub = title.rpartition(" - ")
            title, publisher = head, publisher or pub
        summary = re.sub(r"<[^>]+>", " ", html.unescape(f.get("description") or f.get("summary") or ""))
        items.append({
            "title": title,
            "link": (f.get("link") or "").strip(),
            "published": parse_date(f.get("pubDate") or f.get("published") or f.get("updated")),
            "source": source,
            "publisher": publisher or source,
            "ticker": ticker or "MARKET",
            "summary": re.sub(r"\s+", " ", summary).strip()[:300],
        })
    return items


def build_jobs(tickers, market=False):
    q = urllib.parse.quote_plus
    jobs = []
    if not tickers or market:
        jobs.append(("Google News", None,
                     "https://news.google.com/rss/search?q=" + q("stock market OR Wall Street OR S&P 500 when:2d")
                     + "&hl=en-US&gl=US&ceid=US:en"))
        jobs.append(("Yahoo Finance", None,
                     "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC,%5EDJI,%5EIXIC&region=US&lang=en-US"))
    for t in tickers:
        jobs.append(("Yahoo Finance", t,
                     f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={q(t)}&region=US&lang=en-US"))
        jobs.append(("Google News", t,
                     "https://news.google.com/rss/search?q=" + q(f"{t} stock when:7d") + "&hl=en-US&gl=US&ceid=US:en"))
        jobs.append(("SEC EDGAR", t,
                     "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=" + q(t)
                     + "&type=&dateb=&owner=include&count=20&output=atom"))
    return jobs


def norm_title(t):
    return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip()


def norm_link(u):
    p = urllib.parse.urlsplit(u)
    return (p.netloc.lower().removeprefix("www.") + p.path.rstrip("/")) if p.netloc else u


def dedupe(items, threshold=0.88):
    """Drop repeats by link, then by near-identical title. Keeps the earliest-listed copy,
    and remembers which other sources/tickers also carried it."""
    items = sorted(items, key=lambda x: x["published"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc),
                   reverse=True)
    kept, seen_links = [], {}
    for it in items:
        lk = norm_link(it["link"])
        dup = seen_links.get(lk)
        if dup is None:
            nt = norm_title(it["title"])
            for k in kept:
                if SequenceMatcher(None, nt, k["_nt"]).ratio() >= threshold:
                    dup = k
                    break
        if dup is not None:
            dup["also"].add(it["source"])
            dup["tickers"].add(it["ticker"])
            continue
        it["_nt"] = norm_title(it["title"])
        it["also"], it["tickers"] = set(), {it["ticker"]}
        kept.append(it)
        seen_links[lk] = it
    return kept


def collect(tickers, hours, market=False):
    jobs = build_jobs(tickers, market)
    items, errors = [], []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch, url): (src, t, url) for src, t, url in jobs}
        for fut in cf.as_completed(futs):
            src, t, url = futs[fut]
            try:
                items += parse_feed(fut.result(), src, t)
            except Exception as e:  # keep going if one source fails
                errors.append(f"{src} {t or ''}: {e}")
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    items = [i for i in items if i["published"] is None or i["published"] >= cutoff]
    return dedupe(items), errors


TZ = dt.timezone(dt.timedelta(hours=8))  # 显示用时区（台北/北京时间）


def fmt_time(d):
    return d.astimezone(TZ).strftime("%m-%d %H:%M") if d else "--"


def print_cli(items, limit):
    for it in items[:limit]:
        tk = ",".join(sorted(it["tickers"]))
        stars = "★" * it.get("importance", 0)
        print(f"[{fmt_time(it['published'])}] {tk:<10} {stars} {it.get('title_zh') or it['title']}")
        if it.get("summary_zh"):
            print(f"    {it['summary_zh']}")
        print(f"    {it['publisher']} · {it['source']}  {it['link']}")


def write_html(items, path, tickers, errors):
    rows = []
    for it in items:
        tk = " ".join(f'<span class="tk">{html.escape(t)}</span>' for t in sorted(it["tickers"]))
        cls = "sec" if it["source"] == "SEC EDGAR" else ""
        rows.append(
            f'<li class="{cls}" data-t="{html.escape(" ".join(it["tickers"]))}" data-i="{it.get("importance", 0)}">'
            f'<div class="meta">{fmt_time(it["published"])} {tk} '
            + (f'<span class="star">{"★" * it["importance"]}</span> ' if it.get("importance") else "")
            + f'<span class="pub">{html.escape(it["publisher"])} · {html.escape(it["source"])}</span></div>'
            f'<a href="{html.escape(it["link"])}" target="_blank" rel="noopener">{html.escape(it.get("title_zh") or it["title"])}</a>'
            + (f'<p class="zh">{html.escape(it["summary_zh"])}</p>' if it.get("summary_zh") else "")
            + (f'<p class="en">{html.escape(it["title"])}</p>' if it.get("title_zh") and it["title_zh"] != it["title"]
               else (f'<p>{html.escape(it["summary"])}</p>' if it["summary"] and it["source"] != "Google News" else ""))
            + "</li>")
    tabs = list(tickers or []) + (["MARKET"] if any("MARKET" in i["tickers"] for i in items) and tickers else [])
    buttons = "".join(f'<button onclick="f(\'{html.escape(t)}\')">{html.escape(t)}</button>' for t in tabs)
    err = ("<p class='err'>部分來源失敗: " + html.escape("; ".join(errors)) + "</p>") if errors else ""
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M") + " (UTC+8)"
    doc = f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>美股消息</title>
<style>
:root{{--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#e5e5e5;--acc:#0b63ce;--sec:#fff6e0}}
@media (prefers-color-scheme:dark){{:root{{--bg:#16181c;--fg:#e8e8e8;--mut:#999;--line:#2c2f35;--acc:#6aa8ff;--sec:#2b2615}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Microsoft YaHei",sans-serif}}
main{{max-width:860px;margin:0 auto;padding:16px}}h1{{font-size:22px;margin:8px 0}}
.sub{{color:var(--mut);font-size:13px}}ul{{list-style:none;padding:0}}
li{{padding:10px 8px;border-bottom:1px solid var(--line)}}li.sec{{background:var(--sec)}}
a{{color:var(--acc);text-decoration:none;font-weight:600}}a:hover{{text-decoration:underline}}
.meta{{font-size:12px;color:var(--mut)}}.tk{{background:var(--line);border-radius:4px;padding:0 5px;margin-right:2px;color:var(--fg)}}
p{{margin:4px 0 0;font-size:13px;color:var(--mut)}}p.zh{{color:var(--fg)}}p.en{{font-size:12px}}.star{{color:#e0a100}}.err{{color:#c33}}
button{{margin:2px;padding:4px 10px;border:1px solid var(--line);background:var(--bg);color:var(--fg);border-radius:6px;cursor:pointer}}
input{{padding:5px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);width:200px}}
</style></head><body><main>
<h1>美股消息收集器</h1><div class="sub">更新於 {now} · 共 {len(items)} 條 · 黃色 = SEC 公告</div>
<div style="margin:10px 0"><button onclick="f('')">全部</button>{buttons}
<label style="margin:0 8px;font-size:13px"><input type="checkbox" id="imp" onchange="f(cur)" style="width:auto"> 只看重要 (★4+)</label>
<input id="q" placeholder="關鍵詞過濾…" oninput="f(cur)"></div>{err}
<ul id="l">{''.join(rows)}</ul></main>
<script>let cur='';function f(t){{cur=t;const q=document.getElementById('q').value.toLowerCase();
document.querySelectorAll('#l li').forEach(li=>{{const ok=(!t||li.dataset.t.split(' ').includes(t))&&(!q||li.textContent.toLowerCase().includes(q));
const imp=document.getElementById('imp').checked;li.style.display=(ok&&(!imp||+li.dataset.i>=4))?'':'none'}})}}</script></body></html>"""
    Path(path).write_text(doc, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="美股消息收集器 MVP")
    ap.add_argument("tickers", nargs="*", help="股票代码，如 AAPL NVDA；留空 = 大盘新闻")
    ap.add_argument("--hours", type=int, default=72, help="只保留最近 N 小时 (默认 72)")
    ap.add_argument("--limit", type=int, default=50, help="终端最多显示条数 (默认 50)")
    ap.add_argument("--html", default="news.html", help="HTML 输出路径 (默认 news.html，空字符串 = 不生成)")
    ap.add_argument("--market", action="store_true", help="指定代码时也附带大盘新闻")
    ap.add_argument("--tickers-file", help="从文件读取代码（每行一个，# 开头为注释）")
    ap.add_argument("--zh", action="store_true", help="篩選並翻譯成繁體中文（有 ANTHROPIC_API_KEY 用 Claude，否則免費翻譯）")
    ap.add_argument("--open", action="store_true", help="生成后用浏览器打开")
    a = ap.parse_args()
    tickers = list(a.tickers)
    if a.tickers_file:
        for line in Path(a.tickers_file).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                tickers += line.replace(",", " ").split()
    tickers = list(dict.fromkeys(t.upper() for t in tickers))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console
    items, errors = collect(tickers, a.hours, a.market)
    if a.zh:
        import zh
        n = len(items)
        items = zh.process(items)
        items.sort(key=lambda x: x["published"] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)
        print(f"篩選後 {len(items)} / {n} 條", file=sys.stderr)
    print_cli(items, a.limit)
    print(f"\n共 {len(items)} 條")
    for e in errors:
        print("! 来源失败:", e, file=sys.stderr)
    if a.html:
        Path(a.html).parent.mkdir(parents=True, exist_ok=True)
        write_html(items, a.html, tickers, errors)
        print("HTML:", Path(a.html).resolve())
        if a.open:
            webbrowser.open(Path(a.html).resolve().as_uri())


if __name__ == "__main__":
    main()
