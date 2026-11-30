# 美股消息收集器 MVP

单文件 Python 脚本，只用标准库（Python 3.9+），无需 pip install。

## 来源
- Yahoo Finance RSS（按代码）
- Google News RSS（按代码，或不带代码时抓大盘新闻）
- SEC EDGAR 公告 Atom feed（8-K / 10-Q / 10-K 等，按代码）

## 用法
```
python news.py                        # 大盘新闻
python news.py AAPL NVDA TSLA         # 指定股票
python news.py AAPL --hours 24 --open # 最近 24 小时，生成后打开网页
```
参数：`--hours`（默认 72）、`--limit` 终端显示条数（默认 50）、`--html` 输出路径（默认 news.html）、`--open`。

终端输出一个列表，同时生成 `news.html`：按时间倒序、可按代码切换、可关键词过滤，SEC 公告用黄色标出。

## 去重
先按链接去重，再按标题相似度（≥ 88%）去重，合并同一新闻对应的多个代码。

## 注意
SEC 要求自动化请求带联系方式：把 `news.py` 顶部 `USER_AGENT` 里的邮箱改成你自己的。

## 云端自动运行（GitHub Actions + GitHub Pages）
`.github/workflows/news.yml` 每 2 小时在 GitHub 的服务器上抓一次，把结果发布成网页，不需要你的电脑开着。
1. 把本目录推到一个 GitHub 仓库（免费账号需设为 public 才能用 Pages）。
2. 仓库 Settings → Pages → Source 选 “GitHub Actions”。
3. Settings → Secrets and variables → Actions，新增 `SEC_CONTACT` = 你的邮箱。
4. 改 `tickers.txt` 增减股票，推送后自动重新生成。网页地址：`https://<用户名>.github.io/<仓库名>/`

## 篩選 + 繁體中文翻譯（`--zh`）
- 有 `ANTHROPIC_API_KEY`：用 Claude 篩出重要新聞、翻譯標題、寫一句中文摘要、標 1–5 顆星重要度。在 GitHub 仓库 Secrets 加 `ANTHROPIC_API_KEY` 即可。
  想換模型（例如更便宜的 `claude-haiku-5-5`）：Settings → Secrets and variables → Actions → Variables，新增 `CLAUDE_MODEL`。
- 沒有金鑰：自動改用規則過濾清單文/推廣文 + 免費 Google 翻譯標題（沒有摘要和星級）。
