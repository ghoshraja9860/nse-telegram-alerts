import csv
import html
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
EXTRA_CHAT_ID = "-1005890606242"

# Includes existing CHAT_ID (or comma-separated CHAT_IDS) plus the new group -1005890606242
RAW_CHATS = os.environ.get("CHAT_IDS", os.environ.get("CHAT_ID", ""))
CHAT_IDS = list(dict.fromkeys(
    [c.strip() for c in RAW_CHATS.split(",") if c.strip()] + [EXTRA_CHAT_ID]
))

NSE_HOME = "https://" + ".".join(["www", "nseindia", "com"])
NSE_BULK = "https://" + ".".join(["nsearchives", "nseindia", "com"]) + "/content/equities/bulk.csv"
NSE_BLOCK = "https://" + ".".join(["nsearchives", "nseindia", "com"]) + "/content/equities/block.csv"
NSE_PIT = f"{NSE_HOME}/api/corporates-pit"
BSE_PIT = "https://" + ".".join(["api", "bseindia", "com"]) + "/BseIndiaAPI/api/InsiderTrading/w"
NIFTY500 = "https://" + ".".join(["nsearchives", "nseindia", "com"]) + "/content/indices/ind_nifty500list.csv"
TG_URL = "https://" + ".".join(["api", "telegram", "org"]) + f"/bot{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": f"{NSE_HOME}/"
}

def fmt_inr(num):
    s = str(int(num))
    if len(s) <= 3:
        return s
    last3, rest, parts = s[-3:], s[:-3], []
    while len(rest) > 2:
        parts.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        parts.append(rest)
    return ",".join(reversed(parts)) + "," + last3

def get_nifty500():
    try:
        r = requests.get(NIFTY500, headers=HEADERS, timeout=15)
        if r.status_code == 200 and "Symbol" in r.text:
            lines = [l for l in r.text.splitlines() if l.strip()]
            return {row.get("Symbol", "").strip().upper() for row in csv.DictReader(lines) if row.get("Symbol")}
    except Exception as e:
        print(f"Nifty 500 warning: {e}")
    return set()

def get_bulk_block(today_str, universe):
    deals = []
    for url in [NSE_BULK, NSE_BLOCK]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            if r.status_code == 200 and "Client Name" in r.text:
                lines = [l for l in r.text.splitlines() if l.strip()]
                for row in csv.DictReader(lines):
                    d = {str(k).strip(): str(v).strip() for k, v in row.items() if k and v}
                    if d.get("Date", "").upper() not in ("", today_str):
                        continue
                    sym = d.get("Symbol", "").upper()
                    if universe and sym not in universe:
                        continue
                    try:
                        qty = float(d.get("Quantity Traded", "0").replace(",", ""))
                        price = float(d.get("Trade Price / Wght. Avg. Price", "0").replace(",", ""))
                        deals.append({"qty": qty, "price": price, "client": d.get("Client Name", ""), "symbol": sym, "action": d.get("Buy/Sell", "")})
                    except ValueError:
                        continue
        except Exception as e:
            print(f"Bulk/Block warning: {e}")
    return sorted(deals, key=lambda x: x["qty"], reverse=True)[:20]

def get_insider(ist_now):
    deals = []
    dd_mm_yyyy = ist_now.strftime("%d-%m-%Y")
    yyyymmdd = ist_now.strftime("%Y%m%d")

    try:
        s = requests.Session()
        s.get(NSE_HOME, headers=HEADERS, timeout=12)
        r = s.get(NSE_PIT, params={"index": "equities", "from_date": dd_mm_yyyy, "to_date": dd_mm_yyyy}, headers={**HEADERS, "Accept": "application/json"}, timeout=12)
        print(f"NSE Insider Status: {r.status_code}")
        if r.status_code == 200:
            for item in r.json().get("data", []):
                mode = str(item.get("tdpTransactionType", ""))
                if "BUY" not in mode.upper() and "SELL" not in mode.upper():
                    continue
                try:
                    qty = float(str(item.get("secAcq", "0")).replace(",", ""))
                    val = float(str(item.get("secVal", "0")).replace(",", ""))
                    if qty > 0:
                        deals.append({"qty": qty, "price": round(val / qty, 2) if val > 0 else 0, "client": str(item.get("acqName", "")).strip(), "symbol": str(item.get("symbol", "")).strip().upper(), "action": mode})
                except ValueError:
                    continue
    except Exception as e:
        print(f"NSE Insider skipped: {e}")

    if not deals:
        try:
            bse_h = {"User-Agent": HEADERS["User-Agent"], "Accept": "application/json", "Referer": "https://" + ".".join(["www", "bseindia", "com"]) + "/"}
            r = requests.get(BSE_PIT, params={"scripcode": "", "fromdate": yyyymmdd, "todate": yyyymmdd, "segment": "Equity"}, headers=bse_h, timeout=15)
            print(f"BSE Insider Status: {r.status_code}")
            if r.status_code == 200:
                data = r.json()
                rows = data if isinstance(data, list) else data.get("Table", [])
                for item in rows:
                    mode = str(item.get("MODE", item.get("TransactionType", "")))
                    act = "Buy" if ("ACQUISITION" in mode.upper() or "BUY" in mode.upper()) else ("Sell" if any(x in mode.upper() for x in ["DISPOSAL", "SELL", "SALE"]) else "")
                    if not act:
                        continue
                    comp = str(item.get("COMP_NAME", item.get("Company", ""))).replace("LIMITED", "").replace("Limited", "").replace("LTD.", "").replace("-$", "").strip()
                    try:
                        qty = float(str(item.get("NO_OF_SEC", item.get("Quantity", "0"))).replace(",", ""))
                        val = float(str(item.get("VALUE", item.get("Value", "0"))).replace(",", ""))
                        if qty > 0:
                            deals.append({"qty": qty, "price": round(val / qty, 2) if val > 0 else 0, "client": str(item.get("ACQ_NAME", item.get("PersonName", ""))).strip(), "symbol": comp, "action": act})
                    except ValueError:
                        continue
        except Exception as e:
            print(f"BSE Insider warning: {e}")

    return sorted(deals, key=lambda x: x["qty"], reverse=True)[:20]

def fmt_line(i, d):
    is_buy = "BUY" in d["action"].upper()
    emoji, verb = ("🟢", "B") if is_buy else ("🔴", "S")
    price_txt = f" @ ₹{d['price']}" if d["price"] > 0 else ""
    sym, cli = html.escape(d["symbol"]), html.escape(d["client"])
    return f"{i}. {emoji} <b>{sym}</b> ({verb}) <code>{fmt_inr(d['qty'])}{price_txt}</code> — <code>{cli}</code>"

def send_tg(msg):
    errors = []
    for cid in CHAT_IDS:
        r = requests.post(
            TG_URL,
            json={"chat_id": cid, "text": msg, "parse_mode": "HTML"},
            timeout=15,
        )
        if not r.ok:
            print(f"Telegram Error ({cid}): {r.text}")
            errors.append((cid, r.status_code))
        else:
            print(f"Sent to {cid}")
    if errors:
        raise RuntimeError(f"Failed sending to: {errors}")

ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
today_str = ist_now.strftime("%d-%b-%Y").upper()
universe = get_nifty500()
bulk_block = get_bulk_block(today_str, universe)
insider = get_insider(ist_now)

if bulk_block:
    send_tg(f"📊 <b>Bulk/Block Deals (&gt;₹15k Cr | {ist_now.strftime('%d %b %Y')})</b>\n" + "\n".join(fmt_line(i, d) for i, d in enumerate(bulk_block, 1)))
if insider:
    send_tg(f"🏛 <b>Insider Deals ({ist_now.strftime('%d %b %Y')})</b>\n" + "\n".join(fmt_line(i, d) for i, d in enumerate(insider, 1)))
print(f"Done! Sent {len(bulk_block)} Bulk/Block and {len(insider)} Insider deals to {CHAT_IDS}.")
