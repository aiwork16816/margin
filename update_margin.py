"""
從期交所 OpenAPI 抓最新期貨保證金，產生可離線開啟的查詢網頁「期貨保證金查詢.html」。

用法：
    python update_margin.py          # 抓資料並產生網頁
    python update_margin.py --open   # 產生後自動用瀏覽器打開

資料來源：
    期交所 https://openapi.taifex.com.tw/  （保證金）
    證交所 https://openapi.twse.com.tw/    （上市股票收盤價，用來估算個股期貨保證金金額）
    櫃買   https://www.tpex.org.tw/openapi/ （上櫃股票收盤價）
"""
import json
import sys
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template.html"
OUTPUT = HERE / "期貨保證金查詢.html"          # 電腦本機版（資料內嵌）
SITE = HERE / "docs"                          # 手機版 / GitHub Pages 網站
DATA_JSON = SITE / "data.json"

PWA_HEAD = """<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" type="image/png" href="icons/icon-192.png">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="保證金">"""

TAIFEX = "https://openapi.taifex.com.tw/v1/"
TWSE_PRICE = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_PRICE = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"

# 個股期貨契約單位（股）
STOCK_FUT_SHARES = 2000
SMALL_STOCK_FUT_SHARES = 100


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8-sig"))


def num(s):
    try:
        return float(str(s).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def roc_to_iso(d):
    """1151214 -> 2026-12-14；20261214 -> 2026-12-14"""
    d = str(d).strip()
    if len(d) == 7:
        d = str(int(d[:3]) + 1911) + d[3:]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d


def fixed_rows(items, cat, name_key="Contract"):
    rows = []
    for x in items:
        name = x[name_key]
        rows.append({
            "cat": cat,
            "kind": "選擇權" if "選擇權" in name else "期貨",
            "code": "",
            "name": name,
            "ucode": "",
            "uname": "",
            "level": "",
            "init": num(x["InitialMargin"]),
            "maint": num(x["MaintenanceMargin"]),
            "clear": num(x["ClearingMargin"]),
            "date": roc_to_iso(x["Date"]),
        })
    return rows


def load_prices():
    prices, dates, errors = {}, {}, []
    try:
        tw = fetch(TWSE_PRICE)
        for x in tw:
            p = num(x.get("ClosingPrice"))
            if p:
                prices[x["Code"]] = p
        if tw:
            dates["上市"] = roc_to_iso(tw[0]["Date"])
    except Exception as e:
        errors.append(f"證交所股價抓取失敗：{e}")
    try:
        tp = fetch(TPEX_PRICE)
        for x in tp:
            p = num(x.get("Close"))
            if p and x["SecuritiesCompanyCode"] not in prices:
                prices[x["SecuritiesCompanyCode"]] = p
        if tp:
            dates["上櫃"] = roc_to_iso(tp[0]["Date"])
    except Exception as e:
        errors.append(f"櫃買股價抓取失敗：{e}")
    return prices, dates, errors


def build(log=print):
    """抓取全部資料、寫出 data/margin.json 與查詢網頁，回傳資料 dict。"""
    log("抓取期交所保證金資料…")
    rows = []
    rows += fixed_rows(fetch(TAIFEX + "IndexFuturesAndOptionsMargining"), "股價指數")
    rows += fixed_rows(fetch(TAIFEX + "GoldFuturesAndOptionsMargining"), "商品")
    rows += fixed_rows(fetch(TAIFEX + "FXFuturesAndOptionsMargining"), "匯率", name_key="Contracts")
    rows += fixed_rows(fetch(TAIFEX + "InterestRateFuturesMargining"), "利率")

    for x in fetch(TAIFEX + "SingleStockFuturesETFMargining"):
        rows.append({
            "cat": "ETF期貨", "kind": "期貨",
            "code": x["Contract"], "name": x["ContractName"],
            "ucode": x["UnderlyingSecurityCode"], "uname": x["UnderlyingOfSingleStockFutures"],
            "level": "",
            "init": num(x["InitialMargin"]), "maint": num(x["MaintenanceMargin"]), "clear": num(x["ClearingMargin"]),
            "date": roc_to_iso(x["Date"]),
        })

    log("抓取上市櫃收盤價（估算個股期貨保證金用）…")
    prices, price_dates, errors = load_prices()

    stock = fetch(TAIFEX + "SingleStockFuturesMargining")
    for x in stock:
        small = x["ContractName"].startswith("小型")
        shares = SMALL_STOCK_FUT_SHARES if small else STOCK_FUT_SHARES
        price = prices.get(x["UnderlyingSecurityCode"])
        ri, rm, rc = num(x["InitialMarginRate"]), num(x["MaintenanceMarginRate"]), num(x["ClearingMarginRate"])

        def amt(rate):
            return round(price * shares * rate / 100) if price and rate is not None else None

        rows.append({
            "cat": "個股期貨", "kind": "期貨",
            "code": x["Contract"], "name": x["ContractName"],
            "ucode": x["UnderlyingSecurityCode"], "uname": x["UnderlyingOfSingleStockFutures"],
            "level": x["GroupLevel"],
            "rinit": ri, "rmaint": rm, "rclear": rc,
            "price": price, "shares": shares,
            "init": amt(ri), "maint": amt(rm), "clear": amt(rc),
            "date": roc_to_iso(x["Date"]),
        })

    if len(rows) < 100:
        raise RuntimeError(f"資料筆數異常（只有 {len(rows)} 筆），不覆蓋舊資料")

    margin_dates = sorted({r["date"] for r in rows if r["cat"] != "利率"})
    data = {
        # 雲端主機是 UTC，固定用台灣時間顯示
        "updated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        "marginDate": margin_dates[-1] if margin_dates else "",
        "priceDates": price_dates,
        "warnings": errors,
        "rows": rows,
    }

    SITE.mkdir(exist_ok=True)
    DATA_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    template = TEMPLATE.read_text(encoding="utf-8")
    # 電腦本機版：資料內嵌，可直接雙擊開啟
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    OUTPUT.write_text(template.replace("/*__DATA__*/null", payload), encoding="utf-8")
    # 手機版：讀 data.json、可安裝到主畫面
    web = template.replace('/*__MODE__*/"local"', '"web"').replace("<!--__PWA_HEAD__-->", PWA_HEAD)
    (SITE / "index.html").write_text(web, encoding="utf-8")

    n = {}
    for r in rows:
        n[r["cat"]] = n.get(r["cat"], 0) + 1
    log(f"完成：共 {len(rows)} 筆 " + "、".join(f"{k} {v}" for k, v in n.items()))
    log(f"保證金資料日期：{data['marginDate']}　股價日期：{price_dates}")
    for e in errors:
        log("警告：" + e)
    log(f"已產生：{OUTPUT}")
    log(f"已產生：{SITE / 'index.html'}、{DATA_JSON.name}")
    return data


def main():
    build()
    if "--open" in sys.argv:
        webbrowser.open(OUTPUT.as_uri())


if __name__ == "__main__":
    main()
