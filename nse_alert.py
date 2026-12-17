import csv
import html
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

TOP_N_BULK_BLOCK = 20     # Top 20 Bulk/Block deals (>15k Cr MCap)
TOP_N_INSIDER = 20        # Top 20 Insider deals (all market caps)

DOMAIN_NSE = ".".join(["www", "nseindia", "com"])
DOMAIN_ARCHIVE = ".".join(["nsearchives", "nseindia", "com"])
DOMAIN_NIFTY = ".".join(["www", "niftyindices", "com"])
DOMAIN_BSE_API = ".".join(["api", "bseindia", "com"])
DOMAIN_BSE_WEB = ".".join(["www", "bseindia", "com"])
DOMAIN_TG = ".".join(["api", "telegram", "org"])

NSE_HOME = f"https://{DOMAIN_NSE}"
NSE_BULK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/bulk.csv"
NSE_BLOCK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/block.csv"
NSE_INSIDER_API = f"https://{DOMAIN_NSE}/api/corporates-pit"
BSE_INSIDER_API = f"https://{DOMAIN_BSE_API}/BseIndiaAPI/api/InsiderTrading/w"
NIFTY500_URL = f"https://{DOMAIN_ARCHIVE}/content/indices/ind_nifty500list.csv"
NIFTY500_ALT_URL = f"https://{DOMAIN_NIFTY}/IndexConstituent/ind_nifty500list.csv"
TG_SEND_URL = f"https://{DOMAIN_TG}/bot{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": f"{NSE_HOME}/"
}

def format_indian_number(num):
    s = str(int(num))
    if len(s) <= 3:
        return s
    last3 = s[-3:]
    rest = s[:-3]
    parts = []
    while len(rest) > 2:
        parts.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        parts.append(rest)
    return ",".join(reversed(parts)) + "," + last3

def get_nifty500_symbols():
    symbols = set()
    for url in [NIFTY500_URL, NIFTY500_ALT_URL]:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code == 200 and "Symbol" in resp.text:
                lines = [line for line in resp.text.splitlines() if line.strip()]
                reader = csv.DictReader(lines)
                for row in reader:
                    sym = row.get("Symbol", "").strip().upper()
                    if sym:
                        symbols.add(sym)
                if symbols:
                    print(f"Loaded {len(symbols)} Nifty 500 symbols.")
                    return symbols
        except Exception as e:
            print(f"Warning fetching Nifty 500 list: {e}")
    return symbols

def fetch_bulk_block_deals(today_str, symbols):
    raw_deals = []
    for deal_type, url in [("BULK", NSE_BULK_URL), ("BLOCK", NSE_BLOCK_URL)]:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            print(f"{deal_type} HTTP Status: {resp.status_code}")
            if resp.status_code == 200 and "Client Name" in resp.text:
                lines = [line for line in resp.text.splitlines() if line.strip()]
                reader = csv.DictReader(lines)
                for row in reader:
                    clean_row = {
                        str(k).strip(): str(v).strip()
                        for k, v in row.items()
                        if k is not None and v is not None
                    }
                    raw_deals.append(clean_row)
        except Exception as e:
            print(f"Warning fetching {deal_type} CSV: {e}")

    filtered = []
    for d in raw_deals:
        deal_date = d.get("Date", "").upper()
        if deal_date and deal_date != today_str:
            continue
        symbol = d.get("Symbol", "").upper()
        if symbols and symbol not in symbols:
            continue
        try:
            qty = float(d.get("Quantity Traded", "0").replace(",", ""))
            price = float(d.get("Trade Price / Wght. Avg. Price", "0").replace(",", ""))
        except ValueError:
            continue
        filtered.append({
            "qty": qty,
            "price": price,
            "client": d.get("Client Name", ""),
            "symbol": symbol,
            "action": d.get("Buy/Sell", "")
        })

    return sorted(filtered, key=lambda x: x["qty"], reverse=True)[:TOP_N_BULK_BLOCK]

def fetch_insider_deals(ist_now):
    filtered = []
    dd_mm_yyyy = ist_now.strftime("%d-%m-%Y")
    yyyymmdd = ist_now.strftime("%Y%m%d")

    try:
        session = requests.Session()
        session.get(NSE_HOME, headers=HEADERS, timeout=12)
        resp = session.get(
            NSE_INSIDER_API,
            params={"index": "equities", "from_date": dd_mm_yyyy, "to_date": dd_mm_yyyy},
            headers={**HEADERS, "Accept": "application/json, text/plain, */*"},
            timeout=12
        )
        print(f"NSE INSIDER HTTP Status: {resp.status_code}")
        if resp.status_code == 200:
            for r in resp.json().get("data", []):
                sym = str(r.get("symbol", "")).strip().upper()
                mode = str(r.get("tdpTransactionType", "")).strip()
                if "BUY" not in mode.upper() and "SELL" not in mode.upper():
                    continue
                try:
                    qty = float(str(r.get("secAcq", "0")).replace(",", ""))
                    val = float(str(r.get("secVal", "0")).replace(",", ""))
                    avg_price = round(val / qty, 2) if qty > 0 and val > 0 else 0
                except ValueError:
                    continue
                if qty > 0:
                    filtered.append({
                        "qty": qty,
                        "price": avg_price,
                        "client": str(r.get("acqName", "")).strip(),
                        "symbol": sym,
                        "action": mode
                    })
    except Exception as e:
        print(f"NSE Insider API skipped: {e}")

    if not filtered:
        try:
            bse_headers = {
                "User-Agent": HEADERS["User-Agent"],
                "Accept": "application/json, text/plain, */*",
                "Referer": f"https://{DOMAIN_BSE_WEB}/"
            }
            resp = requests.get(
                BSE_INSIDER_API,
                params={"scripcode": "", "fromdate": yyyymmdd, "todate": yyyymmdd, "segment": "Equity"},
                headers=bse_headers,
                timeout=15
            )
            print(f"BSE INSIDER HTTP Status: {resp.status_code}")
            if resp.status_code == 200:
                data = resp.json()
                rows = data if isinstance(data, list) else data.get("Table", [])
                print(f"Fetched {len(rows)} raw BSE insider rows.")
                for r in rows:
                    raw_comp = str(r.get("COMP_NAME", r.get("Company", ""))).strip()
                    clean_comp = raw_comp.replace("LIMITED", "").replace("Limited", "").replace("LTD.", "").replace("Ltd.", "").replace("-$", "").strip()
                    mode = str(r.get("MODE", r.get("TransactionType", ""))).strip()
                    if "ACQUISITION" in mode.upper() or "BUY" in mode.upper():
                        action = "Buy"
                    elif "DISPOSAL" in mode.upper() or "SELL" in mode.upper() or "SALE" in mode.upper():
                        action = "Sell"
                    else:
                        continue
                    try:
                        qty = float(str(r.get("NO_OF_SEC", r.get("Quantity", "0"))).replace(",", ""))
                        val = float(str(r.get("VALUE", r.get("Value", "0"))).replace(",", ""))
                        avg_price = round(val / qty, 2) if qty > 0 and val > 0 else 0
                    except ValueError:
                        continue
                    if qty > 0:
                        filtered.append({
                            "qty": qty,
                            "price": avg_price,
                            "client": str(r.get("ACQ_NAME", r.get("PersonName", ""))).strip(),
                            "symbol": clean_comp,
                            "action": action
                        })
        except Exception as e:
            print(f"BSE Insider API warning: {e}")

    return sorted(filtered, key=lambda x: x["qty"], reverse=True)[:TOP_N_INSIDER]

def format_line(idx, d):
    is_buy = "BUY" in d["action"].upper()
    emoji = "🟢" if is_buy else "🔴"
    verb = "B" if is_buy else "S"
    qty_str = format_indian_number(d["qty"])
    price_txt = f" @ ₹{d['price']}" if d["price"] > 0 else ""
    symbol = html.escape(d["symbol"])
    client = html.escape(d["client"])
    c_open = "<" + "code" + ">"
    c_close = "</" + "code" + ">"
    return f"{idx}. {emoji} <b>{symbol}</b> ({verb}) {c_open}{qty_str}{price_txt}{c_close} — {c_open}{client}{c_close}"

def send_telegram(message):
    response = requests.post(
        TG_SEND_URL,
        json={"chat_id": CHAT_ID, "text": message, "parse_mode": "HTML"},
        timeout=15
    )
    if not response.ok:
        print(f"Telegram API Error: {response.text}")
    response.raise_for_status()

def main():
    print("Starting NSE/BSE Alert Script...")
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    today_str = ist_now.strftime("%d-%b-%Y").upper()

    symbols = get_nifty500_symbols()
    bulk_block = fetch_bulk_block_deals(today_str, symbols)
    insider = fetch_insider_deals(ist_now)

    if bulk_block:
        lines = [format_line(idx, d) for idx, d in enumerate(bulk_block, start=1)]
        msg = f"📊 <b>Bulk/Block Deals (&gt;₹15k Cr | {ist_now.strftime('%d %b %Y')})</b>\n" + "\n".join(lines)
        send_telegram(msg)
        print(f"Sent {len(bulk_block)} Bulk/Block deals.")

    if insider:
        lines = [format_line(idx, d) for idx, d in enumerate(insider, start=1)]
        msg = f"🏛 <b>Insider Deals ({ist_now.strftime('%d %b %Y')})</b>\n" + "\n".join(lines)
        send_telegram(msg)
        print(f"Sent {len(insider)} Insider deals.")

    if not bulk_block and not insider:
        print(f"No Bulk/Block or Insider deals found for {today_str}.")

