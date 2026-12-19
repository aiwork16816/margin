"""
從期交所 OpenAPI 抓最新期貨保證金，產生可離線開啟的查詢網頁「期貨保證金查詢.html」。

用法：
    python update_margin.py          # 抓資料並產生網頁
    python update_margin.py --open   # 產生後自動用瀏覽器打開

資料來源：
    期交所 https://openapi.taifex.com.tw/  （保證金）
    期交所 https://www.taifex.com.tw/cht/3/futDataDown （每日期貨行情：收盤價）
    證交所、櫃買 OpenAPI （備援：某檔個股期貨沒有期貨價格時，改用現股收盤價）
"""
import csv
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "template.html"
VERSION_FILE = HERE / "version.json"           # 網頁版本號
QR_LIB = HERE / "vendor" / "qrcode.js"          # 自選股傳送用的 QR Code 產生器（MIT 授權）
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
# ETF 期貨契約單位（受益權單位）
ETF_FUT_UNITS = 10000
SMALL_ETF_FUT_UNITS = 1000

FUT_CSV = "https://www.taifex.com.tw/cht/3/futDataDown"

# 保證金表的商品名稱 -> (契約代號, 價格每變動 1 的損益金額, 幣別)
# 出處：期交所各商品契約規格 https://www.taifex.com.tw/cht/2/<代號>（2026-12-19 逐一核對）
CONTRACTS = {
    "臺股期貨": ("TX", 200, "元"),
    "小型臺指": ("MTX", 50, "元"),
    "客製化小型臺指期貨": ("MXFFX", 50, "元"),
    "微型臺指期貨": ("TMF", 10, "元"),
    "臺灣中型100期貨": ("M1F", 10, "元"),
    "電子期貨": ("TE", 4000, "元"),
    "小型電子期貨": ("ZEF", 500, "元"),
    "金融期貨": ("TF", 1000, "元"),
    "小型金融期貨": ("ZFF", 250, "元"),
    "非金電期貨": ("XIF", 10, "元"),
    "櫃買期貨": ("GTF", 4000, "元"),
    "富櫃200期貨": ("G2F", 50, "元"),
    "臺灣永續期貨": ("E4F", 100, "元"),
    "臺灣生技期貨": ("BTF", 50, "元"),
    "半導體30期貨": ("SOF", 50, "元"),
    "航運期貨": ("SHF", 1000, "元"),
    "東證期貨": ("TJF", 200, "元"),
    "美國道瓊期貨": ("UDF", 20, "元"),
    "美國標普500期貨": ("SPF", 200, "元"),
    "美國那斯達克100期貨": ("UNF", 50, "元"),
    "美國費城半導體期貨": ("SXF", 80, "元"),
    "英國富時100期貨": ("F1F", 50, "元"),
    "黃金期貨": ("GDF", 1, "美元"),
    "臺幣黃金期貨": ("TGF", 10, "元"),
    "布蘭特原油期貨": ("BRF", 200, "元"),
    "小型美元兌人民幣期貨": ("RTF", 20000, "人民幣"),
    "美元兌人民幣期貨": ("RHF", 100000, "人民幣"),
    "歐元兌美元期貨": ("XEF", 20000, "美元"),
    "美元兌日圓期貨": ("XJF", 20000, "日圓"),
    "英鎊兌美元期貨": ("XBF", 20000, "美元"),
    "澳幣兌美元期貨": ("XAF", 25000, "美元"),
}
# 最小跳動點（1 個 tick）。出處同上，各商品契約規格的「最小升降單位」
TICKS = {
    "TE": 0.05, "ZEF": 0.05, "TF": 0.2, "ZFF": 0.2, "GTF": 0.05, "SHF": 0.05,
    "TJF": 0.25, "SPF": 0.25, "SXF": 0.5, "GDF": 0.1, "TGF": 0.5, "BRF": 0.5,
    "RTF": 0.0001, "RHF": 0.0001, "XEF": 0.0001, "XJF": 0.01, "XBF": 0.0001, "XAF": 0.0001,
    **dict.fromkeys(("TX", "MTX", "MXFFX", "TMF", "M1F", "XIF", "G2F", "E4F", "BTF", "SOF", "UDF", "UNF", "F1F"), 1),
}
# 個股、ETF 期貨的跳動點隨價格分級：(未滿此價格, 跳動點)
# 出處：https://www.taifex.com.tw/cht/2/sTF （500～2500 元為 1 元是 2026-07-06 新制）
STOCK_TICKS = [(10, 0.01), (50, 0.05), (100, 0.1), (500, 0.5), (2500, 1), (math.inf, 5)]
ETF_TICKS = [(50, 0.01), (math.inf, 0.05)]

# 不能像一般商品直接下單的契約。其餘都是期交所掛牌的國內期貨，證券商與期貨商都能受託
# （金管會 102.9.27 金管證期字第 10200251411 號令：業務範圍為國內期貨及選擇權契約）
NOT_DIRECT = {
    "MXFFX": "需先請期貨商申請掛牌",
    "GBF": "契約已廢止，無法交易",
}

# 沒有自己的公開報價、改參考其他商品價格的契約
PRICE_PROXY = {"MXFFX": ("MTX", "參考小型臺指")}


# XQ 有「含夜盤」（月份前加 N）寫法、且查得到實際使用例的商品
XQ_NIGHT = {"TX", "MTX", "TMF"}


def xq_code(code, cat):
    """XQ 全球贏家的近月商品代號：FI + 期交所代號 + *1。
    個股／ETF 期貨用完整代號（CDF -> FICDF*1），其他三碼商品要去掉尾碼 F（UNF -> FIUN*1）。
    2026-12-19 以 XQ 官方論壇、說明頁與元大期貨商品表比對；MXFFX 查無代號，不提供。"""
    if not code or code == "MXFFX":
        return {}
    base = "FI" + (code[:-1] if cat not in ("個股期貨", "ETF期貨") and len(code) == 3 and code.endswith("F") else code)
    return {"xq": base + "*1", **({"xqn": base + "N*1"} if code in XQ_NIGHT else {})}


def tick_info(row):
    """1 個 tick 的大小、每口金額（以契約計價幣別），個股／ETF 期貨另附適用的價格區間。"""
    if row["cat"] in ("個股期貨", "ETF期貨"):
        if not row.get("price"):
            return {}
        low = 0
        for high, tick in STOCK_TICKS if row["cat"] == "個股期貨" else ETF_TICKS:
            if row["price"] < high:
                break
            low = high
        span = f"未滿 {high} 元" if not low else f"{low:,} 元以上" if high == math.inf else f"{low:,}～未滿 {high:,} 元"
    else:
        tick, span = TICKS.get(row["code"]), ""
        if not tick or not row["mult"]:
            return {}
    return {"tick": tick, "tickAmt": round(tick * row["mult"], 4), **({"tickSpan": span} if span else {})}


def night_hours(row):
    """夜盤（盤後交易時段）時間。出處：期交所各商品契約規格與股票期貨標的名單（2026-12-19 核對）。"""
    late = row["cat"] in ("匯率", "個股期貨", "ETF期貨") or row["code"] in ("TJF", "GDF", "TGF")
    return ("17:25" if late else "15:00") + "～次日 05:00"


def page_version(digest):
    """網頁版本號。和上次 commit 的網頁內容不同時，最後一碼自動加 1；只更新保證金資料不會變。
    以 commit 為基準，開發時重複產生網頁不會一直跳號。要改大版本，直接把 version.json 的 version 改大。"""
    def parts(v):
        return [int(n) for n in v.split(".")]
    now = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    try:
        out = subprocess.run(["git", "show", "HEAD:version.json"], cwd=HERE, capture_output=True, check=True).stdout
        old = json.loads(out.decode("utf-8"))
    except (OSError, subprocess.CalledProcessError, ValueError):
        old = None  # 沒有 git 或還沒有 commit 過：沿用檔案裡的版本
    version = now["version"]
    if old and old["hash"] != digest:
        a, b, c = parts(old["version"])
        version = max(f"{a}.{b}.{c + 1}", version, key=parts)
    new = {"version": version, "hash": digest}
    if new != now:
        VERSION_FILE.write_text(json.dumps(new) + "\n", encoding="utf-8")
    return version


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
        code, mult, cur = CONTRACTS.get(name, ("", None, "元"))
        rows.append({
            "cat": cat,
            "kind": "選擇權" if "選擇權" in name else "期貨",
            "code": code, "mult": mult, "cur": cur,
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


def expired(month, date):
    """到期月份契約在第三個星期三（最後交易日）當天收盤後就不再適合當參考價。"""
    y, m, d = map(int, date.split("-"))
    if month != f"{y}{m:02d}":
        return month < f"{y}{m:02d}"
    first = datetime(y, m, 1).weekday()
    return d >= 1 + (2 - first) % 7 + 14


def pick_quotes(records):
    """records: (日期, 契約, 到期月份, 收盤價, 成交量, 結算價, 漲跌價)，只含一般交易時段。
    取最近交易日、成交量最大的月份契約；當天沒成交就用結算價。
    漲跌依期交所定義，和前一交易日的結算價相比；當天沒成交時以兩天的結算價相減。"""
    latest = max((r[0] for r in records if r[1] == "TX"), default=None)
    groups, before = {}, {}
    for date, code, month, close, vol, settle, change in records:
        if settle and date < latest and date > before.get((code, month), ("",))[0]:
            before[code, month] = (date, settle)
        if date == latest and re.fullmatch(r"\d{6}", month) and (close or settle):
            groups.setdefault(code, []).append((month, close, vol or 0, settle, change))
    quotes = {}
    for code, rows in groups.items():
        rows = [r for r in rows if not expired(r[0], latest)] or rows
        month, close, _, settle, change = min(rows, key=lambda r: (r[1] is None, -r[2], r[0]))
        quotes[code] = {"price": close or settle, "month": month, "settled": not close}
        if not close and (code, month) in before:
            change = settle - before[code, month][1]
        if change is not None:
            price = close or settle
            quotes[code].update(chg=round(change, 4), chgp=round(change / (price - change) * 100, 2))
    return quotes, latest


def load_futures():
    """期交所每日期貨行情，回傳 (報價, 日期, 有夜盤的契約代號)。先用官網下載檔（當天就有），失敗才用 OpenAPI（會晚一天）。"""
    try:
        today = datetime.now(timezone(timedelta(hours=8)))
        form = {"down_type": "1", "commodity_id": "all",
                "queryStartDate": (today - timedelta(days=14)).strftime("%Y/%m/%d"),
                "queryEndDate": today.strftime("%Y/%m/%d")}
        req = urllib.request.Request(FUT_CSV, data=urllib.parse.urlencode(form).encode(),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            text = r.read().decode("cp950", "replace")
        table = list(csv.DictReader(io.StringIO(text), restkey="_"))
        recs = [(x["交易日期"].strip().replace("/", "-"), x["契約"].strip(), x["到期月份(週別)"].strip(),
                 num(x["收盤價"]), num(x["成交量"]), num(x["結算價"]), num(x["漲跌價"]))
                for x in table if x["交易時段"] == "一般"]
        quotes, date = pick_quotes(recs)
        if len(quotes) >= 100:
            # 夜盤名單取最近一個有盤後行情的交易日，期交所增減商品時會自動跟著變
            after = [(x["交易日期"], x["契約"].strip()) for x in table if x["交易時段"] == "盤後"]
            last = max((d for d, _ in after), default=None)
            return quotes, date, {c for d, c in after if d == last}
    except Exception as e:
        print("期貨行情下載檔失敗，改用 OpenAPI：", e)
    table = fetch(TAIFEX + "DailyMarketReportFut")
    recs = [(roc_to_iso(x["Date"]), x["Contract"], x["ContractMonth(Week)"].strip(),
             num(x["Last"]), num(x["Volume"]), num(x["SettlementPrice"]), num(x["Change"]))
            for x in table if x["TradingSession"] == "一般"]
    return (*pick_quotes(recs), {x["Contract"] for x in table if x["TradingSession"] == "盤後"})


def decimals(code, price):
    if code in ("RTF", "RHF", "XEF", "XBF", "XAF"):
        return 4
    if price < 50 or code == "XJF":
        return 2
    return 1 if price < 5000 else 0


def call_prices(row):
    """以收盤價進場、帳戶剛好放一份原始保證金時，會收到追繳通知的價位 (多單, 空單)。

    權益數 = 原始保證金 + 損益，跌破維持保證金即追繳。
    固定金額：價差 = (原始 - 維持) / 每點價值
    個股期貨：維持保證金 = 當時價格 × 股數 × 維持比例，會跟著價格變動，解方程式得
              多單 P(1-原始)/(1-維持)、空單 P(1+原始)/(1+維持)
    """
    p = row["price"]
    if "rinit" in row:
        i, m = row["rinit"] / 100, row["rmaint"] / 100
        lo, hi = p * (1 - i) / (1 - m), p * (1 + i) / (1 + m)
    else:
        gap = (row["init"] - row["maint"]) / row["mult"]
        lo, hi = p - gap, p + gap
    # 往「較早收到通知」的方向取整，寧可早提醒
    k = 10 ** decimals(row["code"], p)
    return math.ceil(round(lo * k, 6)) / k, math.floor(round(hi * k, 6)) / k


def load_fx():
    """外幣計價商品換算用：1 單位外幣等於多少新臺幣（期交所每日外幣參考匯率）。"""
    x = max(fetch(TAIFEX + "DailyForeignExchangeRates"), key=lambda r: r["Date"])
    usd = num(x["USD/NTD"])
    return {"美元": usd, "人民幣": num(x["RMB/NTD"]), "日圓": usd / num(x["USD/JPY"])}, roc_to_iso(x["Date"])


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
    """抓取全部資料、寫出 docs/data.json 與查詢網頁，回傳資料 dict。"""
    log("抓取期交所保證金資料…")
    rows = []
    rows += fixed_rows(fetch(TAIFEX + "IndexFuturesAndOptionsMargining"), "股價指數")
    rows += fixed_rows(fetch(TAIFEX + "GoldFuturesAndOptionsMargining"), "商品")
    rows += fixed_rows(fetch(TAIFEX + "FXFuturesAndOptionsMargining"), "匯率", name_key="Contracts")
    rows += fixed_rows(fetch(TAIFEX + "InterestRateFuturesMargining"), "利率")

    for x in fetch(TAIFEX + "SingleStockFuturesETFMargining"):
        rows.append({
            "cat": "ETF期貨", "kind": "期貨",
            "code": x["Contract"], "name": x["ContractName"], "cur": "元",
            "mult": SMALL_ETF_FUT_UNITS if x["ContractName"].startswith("小型") else ETF_FUT_UNITS,
            "ucode": x["UnderlyingSecurityCode"], "uname": x["UnderlyingOfSingleStockFutures"],
            "level": "",
            "init": num(x["InitialMargin"]), "maint": num(x["MaintenanceMargin"]), "clear": num(x["ClearingMargin"]),
            "date": roc_to_iso(x["Date"]),
        })

    log("抓取期貨收盤價…")
    errors, price_dates, quotes, night = [], {}, {}, set()
    try:
        quotes, qdate, night = load_futures()
        price_dates["期貨"] = qdate
    except Exception as e:
        errors.append(f"期貨收盤價抓取失敗：{e}")

    fx = {}
    try:
        fx, price_dates["匯率"] = load_fx()
    except Exception as e:
        errors.append(f"匯率抓取失敗，外幣計價商品無法計算可買口數：{e}")

    stock = fetch(TAIFEX + "SingleStockFuturesMargining")
    prices = {}
    if any(x["Contract"] not in quotes for x in stock):
        prices, spot_dates, spot_errors = load_prices()
        price_dates.update(spot_dates)
        errors += spot_errors
    for x in stock:
        small = x["ContractName"].startswith("小型")
        shares = SMALL_STOCK_FUT_SHARES if small else STOCK_FUT_SHARES
        q = quotes.get(x["Contract"])
        price = q["price"] if q else prices.get(x["UnderlyingSecurityCode"])
        ri, rm, rc = num(x["InitialMarginRate"]), num(x["MaintenanceMarginRate"]), num(x["ClearingMarginRate"])

        def amt(rate):
            return round(price * shares * rate / 100) if price and rate is not None else None

        rows.append({
            "cat": "個股期貨", "kind": "期貨",
            "code": x["Contract"], "name": x["ContractName"],
            "ucode": x["UnderlyingSecurityCode"], "uname": x["UnderlyingOfSingleStockFutures"],
            "level": x["GroupLevel"],
            "rinit": ri, "rmaint": rm, "rclear": rc,
            "price": price, "mult": shares, "cur": "元",
            **({} if q or not price else {"note": "現股價"}),
            "init": amt(ri), "maint": amt(rm), "clear": amt(rc),
            "date": roc_to_iso(x["Date"]),
        })

    for r in rows:
        r.update(xq_code(r["code"], r["cat"]))
        src, note = PRICE_PROXY.get(r["code"], (r["code"], ""))
        q = quotes.get(src)
        if q:
            r["price"], r["month"] = q["price"], q["month"]
            r.update({k: q[k] for k in ("chg", "chgp") if k in q})
            note = note or ("結算價" if q["settled"] else "")
            if note:
                r["note"] = note
        if r.get("price") and r["mult"] and r["init"] is not None and r["maint"] is not None:
            r["callLong"], r["callShort"] = call_prices(r)
            r["dec"] = decimals(r["code"], r["price"])
        elif r["kind"] == "期貨" and not r["mult"] and r["cat"] != "利率":
            errors.append(f"「{r['name']}」是新商品，尚未設定每點價值，無法計算補保證金價位")

    if quotes and not night:
        errors.append("期交所行情沒有盤後資料，暫時無法判斷哪些商品有夜盤")
    for r in rows:
        r.update(tick_info(r))
        if r["code"] in night:
            r["night"] = night_hours(r)
        if r["kind"] == "期貨":
            if r["code"] in TICKS or r["cat"] in ("個股期貨", "ETF期貨") or r["name"] in NOT_DIRECT:
                why = NOT_DIRECT.get(r["code"] or r["name"], "")
                # 期貨行情有抓到，卻獨缺這檔：可能暫停交易
                if not why and quotes and r["code"] not in quotes:
                    why = "目前沒有期貨報價，可能暫停交易"
            else:
                errors.append(f"「{r['name']}」是新商品，尚未設定跳動點")
                why = ""
            r["direct"] = not why
            if why:
                r["why"] = why

    if len(rows) < 100:
        raise RuntimeError(f"資料筆數異常（只有 {len(rows)} 筆），不覆蓋舊資料")

    margin_dates = sorted({r["date"] for r in rows if r["cat"] != "利率"})
    template = TEMPLATE.read_text(encoding="utf-8").replace("/*__QRCODE__*/", QR_LIB.read_text(encoding="utf-8"))
    # 手機用 data.json 裡的版本比對，發現不同就換成新版網頁
    app = page_version(hashlib.sha1(template.encode("utf-8")).hexdigest()[:12])
    template = template.replace("__APP_VERSION__", app)
    data = {
        "app": app,
        # 雲端主機是 UTC，固定用台灣時間顯示
        "updated": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M"),
        "marginDate": margin_dates[-1] if margin_dates else "",
        "priceDates": price_dates,
        "fx": fx,
        "warnings": errors,
        "rows": rows,
    }

    SITE.mkdir(exist_ok=True)
    DATA_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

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
    log(f"保證金資料日期：{data['marginDate']}　價格日期：{price_dates}")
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
