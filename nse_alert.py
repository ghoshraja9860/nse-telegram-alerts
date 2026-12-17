import csv
import html
import os
import time
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

TOP_N_DEALS = 20          # Send up to Top 20 deals
MIN_MCAP_CRORES = 15000   # Only include stocks with Market Cap > ₹15,000 Cr

# Build domains cleanly without inline URL auto-linking
DOMAIN_NSE = ".".join(["www", "nseindia", "com"])
DOMAIN_ARCHIVE = ".".join(["nsearchives", "nseindia", "com"])
DOMAIN_TG = ".".join(["api", "telegram", "org"])

NSE_HOME = f"https://{DOMAIN_NSE}"
NSE_BULK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/bulk.csv"
NSE_BLOCK_URL = f"https://{DOMAIN_ARCHIVE}/content/equities/block.csv"
NSE_QUOTE_API = f"https://{DOMAIN_NSE}/api/quote-equity"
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

def fetch_nse_csv_deals():
    deals = []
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
                    deals.append(clean_row)
        except Exception as e:
            print(f"Warning fetching {deal_type} CSV: {e}")
    return deals

def get_nse_market_caps(symbols):
    """Fetches exact Market Cap (in ₹ Crores) directly from NSE's quote API."""
    mcap_map = {}
    unique_symbols = sorted(set(s for s in symbols if s))
    if not unique_symbols:
        return mcap_map

    session = requests.Session()
    try:
        session.get(NSE_HOME, headers=HEADERS, timeout=15)
    except Exception as e:
        print(f"NSE session init warning: {e}")

    for sym in unique_symbols:
        try:
            resp = session.get(
                NSE_QUOTE_API,
                params={"symbol": sym},
                headers=HEADERS,
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                sec_info = data.get("securityInfo", {})
                price_info = data.get("priceInfo", {})
                issued_shares = float(sec_info.get("issuedSize", 0))
                last_price = float(price_info.get("lastPrice", 0))
                if issued_shares > 0 and last_price > 0:
                    mcap_map[sym] = round((issued_shares * last_price) / 1e7, 2)
            time.sleep(0.15)  # Polite pacing to avoid rate limits
        except Exception:
            continue
    return mcap_map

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

    deals = fetch_nse_csv_deals()
    print(f"Fetched {len(deals)} total deals from NSE archives.")

    todays_deals = []
    for d in deals:
        deal_date = d.get("Date", "").upper()
        if deal_date and deal_date != today_str:
            continue

        try:
            qty = float(d.get("Quantity Traded", "0").replace(",", ""))
            price = float(d.get("Trade Price / Wght. Avg. Price", "0").replace(",", ""))
        except ValueError:
            continue

        todays_deals.append({
            "qty": qty,
            "price": price,
            "client": d.get("Client Name", ""),
            "symbol": d.get("Symbol", ""),
            "action": d.get("Buy/Sell", "")
        })

    mcap_map = get_nse_market_caps([d["symbol"] for d in todays_deals])
    print(f"Retrieved NSE market caps for {len(mcap_map)} symbols.")

    large_cap_deals = [
        d for d in todays_deals
        if mcap_map.get(d["symbol"], 0) > MIN_MCAP_CRORES
    ]

    top_deals = sorted(large_cap_deals, key=lambda x: x["qty"], reverse=True)[:TOP_N_DEALS]

    if top_deals:
        lines = []
        for idx, d in enumerate(top_deals, start=1):
            is_buy = "BUY" in d["action"].upper()
            emoji = "🟢" if is_buy else "🔴"
            verb = "B" if is_buy else "S"
            qty_str = format_indian_number(d["qty"])
            symbol = html.escape(d["symbol"])
            client = html.escape(d["client"])
            lines.append(
                f"{idx}. {emoji} <b>{symbol}</b> ({verb}) <code>{qty_str} @ ₹{d['price']}</code> — <code>{client}</code>"
            )

        header = (
            f"📊 <b>NSE Top {len(top_deals)} High-Qty Deals (&gt;₹15k Cr MCap | {ist_now.strftime('%d %b %Y')})</b>\n\n"
        )
        send_telegram(header + "\n".join(lines))
        print(f"Successfully sent {len(top_deals)} >15k Cr MCap deals to Telegram.")
    else:
        print(f"No deals found with Market Cap > ₹{MIN_MCAP_CRORES} Cr for {today_str}.")

if __name__ == "__main__":
    main()
