import csv
import html
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

TOP_N_BULK_BLOCK = 20     # Top 20 Bulk/Block deals by share quantity
TOP_N_INSIDER = 15        # Top 15 Insider (PIT) deals by share quantity

# Build domains cleanly without inline URL auto-linking
DOMAIN_NSE = ".".join(["www", "nseindia", "com"])
DOMAIN_ARCHIVE = ".".join(["nsearchives", "nseindia", "com"])
DOMAIN_NIFTY = ".".join(["www", "niftyindices", "com"])
DOMAIN_TG = ".".join(["api", "telegram", "org"])

NSE_HOME = f"https://{DOMAIN_NSE}"
NSE_BULK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/bulk.csv"
NSE_BLOCK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/block.csv"
NSE_INSIDER_API = f"https://{DOMAIN_NSE}/api/corporates-pit"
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
    """Fetches NSE's official Nifty 500 constituent list (~>₹15,000 Cr MCap universe)."""
    symbols = set()
    for url in [NIFTY500_URL, NIFTY500_ALT_URL]:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code == 200 and "Symbol" in resp.text:
                lines = [line for line in resp.text.splitlines() if line.strip()]
                reader = csv.DictReader(lines)
                for row in reader:
                    sym = row.get("Symbol", "").strip()
                    if sym:
                        symbols.add(sym)
                if symbols:
                    print(f"Loaded {len(symbols)} Nifty 500 (>~₹15k Cr MCap) symbols.")
                    return symbols
        except Exception as e:
            print(f"Warning fetching Nifty 500 list: {e}")
    return symbols

def fetch_bulk_block_deals(today_str, universe):
    raw_deals = []
    sources = [
        ("BULK", NSE_BULK_URL),
        ("BLOCK", NSE_BLOCK_URL),
    ]
    for deal_type, url in sources:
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
                    clean_row["dealType"] = deal_type
                    raw_deals.append(clean_row)
        except Exception as e:
            print(f"Warning fetching {deal_type} CSV: {e}")

    filtered = []
    for d in raw_deals:
        deal_date = d.get("Date", "").upper()
        if deal_date and deal_date != today_str:
            continue

        symbol = d.get("Symbol", "")
        if universe and symbol not in universe:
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

def fetch_insider_deals(today_str, universe):
    """Fetches SEBI PIT Regulation 7(2) Insider Trading disclosures for today."""
    session = requests.Session()
    try:
        session.get(NSE_HOME, headers=HEADERS, timeout=15)
        resp = session.get(
            NSE_INSIDER_API,
            params={"index": "equities", "from_date": today_str, "to_date": today_str},
            headers={**HEADERS, "Accept": "application/json, text/plain, */*"},
            timeout=15
        )
        print(f"INSIDER API HTTP Status: {resp.status_code}")
        if resp.status_code != 200:
            return []

        records = resp.json().get("data", [])
        print(f"Fetched {len(records)} raw insider disclosures.")
    except Exception as e:
        print(f"Warning fetching Insider API: {e}")
        return []

    filtered = []
    for r in records:
        symbol = str(r.get("symbol", "")).strip()
        if universe and symbol not in universe:
            continue

        mode = str(r.get("tdpTransactionType", "")).strip()  # e.g., Buy, Sell, Pledge
        if "BUY" not in mode.upper() and "SELL" not in mode.upper():
            continue

        try:
            qty = float(str(r.get("secAcq", "0")).replace(",", ""))
            val = float(str(r.get("secVal", "0")).replace(",", ""))
            avg_price = round(val / qty, 2) if qty > 0 and val > 0 else 0
        except ValueError:
            continue

        if qty <= 0:
            continue

        filtered.append({
            "qty": qty,
            "price": avg_price,
            "client": str(r.get("acqName", "")).strip(),
            "role": str(r.get("personCategory", "")).strip(),
            "symbol": symbol,
            "action": mode
        })

    return sorted(filtered, key=lambda x: x["qty"], reverse=True)[:TOP_N_INSIDER]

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
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    today_str = ist_now.strftime("%d-%b-%Y").upper()

    universe = get_nifty500_symbols()
    bulk_block = fetch_bulk_block_deals(today_str, universe)
    insider = fetch_insider_deals(today_str, universe)

    sections = []

    if bulk_block:
        lines = []
        for idx, d in enumerate(bulk_block, start=1):
            is_buy = "BUY" in d["action"].upper()
            emoji = "🟢" if is_buy else "🔴"
            verb = "B" if is_buy else "S"
            qty_str = format_indian_number(d["qty"])
            symbol = html.escape(d["symbol"])
            client = html.escape(d["client"])
            lines.append(
                f"{idx}. {emoji} <b>{symbol}</b> ({verb}) <code>{qty_str} @ ₹{d['price']}</code> — <code>{client}</code>"
            )
        sections.append(
            f"📊 <b>NSE Bulk/Block Deals (&gt;₹15k Cr | {ist_now.strftime('%d %b %Y')})</b>\n"
            + "\n".join(lines)
        )

    if insider:
        lines = []
        for idx, d in enumerate(insider, start=1):
            is_buy = "BUY" in d["action"].upper()
            emoji = "🟢" if is_buy else "🔴"
            verb = "B" if is_buy else "S"
            qty_str = format_indian_number(d["qty"])
            price_txt = f" @ ₹{d['price']}" if d["price"] > 0 else ""
            symbol = html.escape(d["symbol"])
            client = html.escape(d["client"])
            lines.append(
                f"{idx}. {emoji} <b>{symbol}</b> ({verb}) <code>{qty_str}{price_txt}</code> — <code>{client}</code>"
            )
        sections.append(
            f"🏛 <b>NSE Insider Deals (Promoter/PIT | {ist_now.strftime('%d %b %Y')})</b>\n"
            + "\n".join(lines)
        )

    if sections:
        for sec in sections:
            send_telegram(sec)
        print(f"Sent {len(bulk_block)} Bulk/Block and {len(insider)} Insider deals to Telegram.")
    else:
        print(f"No >₹15k Cr Bulk/Block or Insider deals found for {today_str}.")

if __name__ == "__main__":
    main()
