# 美股消息收集器 MVP

單檔案 Python 程式，只用標準函式庫（Python 3.9+），無需 pip install。

## 來源
- Yahoo Finance RSS（按代號）
- Google News RSS（按代號，或不帶代號時抓大盤新聞）
- SEC EDGAR 公告 Atom feed（8-K / 10-Q / 10-K 等，按代號）

## 用法
```
python news.py                        # 大盤新聞
python news.py AAPL NVDA TSLA         # 指定股票
python news.py AAPL --hours 24 --open # 最近 24 小時，生成後打開網頁
```
參數：`--hours`（預設 72）、`--limit` 終端機顯示條數（預設 50）、`--html` 輸出路徑（預設 news.html）、`--open`。

終端機輸出一個列表，同時生成 `news.html`：按時間倒序、可按代號切換、可關鍵詞過濾，SEC 公告用黃色標出。

## 去重
先按連結去重，再按標題相似度（≥ 88%）去重，合併同一新聞對應的多個代號。

## 注意
SEC 要求自動化請求帶聯繫方式：把 `news.py` 頂部 `USER_AGENT` 裡的電郵改成你自己的。

## 雲端自動運行（GitHub Actions + GitHub Pages）
`.github/workflows/news.yml` 每 2 小時在 GitHub 的伺服器上抓一次，把結果發佈成網頁，不需要你的電腦開著。
1. 把本目錄推到一個 GitHub 倉庫（免費帳號需設為 public 才能用 Pages）。
2. 倉庫 Settings → Pages → Source 選 “GitHub Actions”。
3. Settings → Secrets and variables → Actions，新增 `SEC_CONTACT` = 你的電郵。
4. 改 `tickers.txt` 增減股票，推送後自動重新生成。網頁地址：`https://<用戶名>.github.io/<倉庫名>/`

## 篩選 + 繁體中文翻譯（`--zh`）
- 有 `ANTHROPIC_API_KEY`：用 Claude 篩出重要新聞、翻譯標題、寫一句中文摘要、標 1–5 顆星重要度。在 GitHub 倉庫 Secrets 加 `ANTHROPIC_API_KEY` 即可。
  想換模型（例如更便宜的 `claude-haiku-5-5`）：Settings → Secrets and variables → Actions → Variables，新增 `CLAUDE_MODEL`。
- 沒有金鑰：自動改用規則過濾清單文/推廣文 + 免費 Google 翻譯標題（沒有摘要和星級）。
