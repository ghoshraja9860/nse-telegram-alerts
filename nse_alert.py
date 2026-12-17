import csv
import html
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

TOP_N_DEALS = 20          # Send up to Top 20 deals
MIN_MCAP_CRORES = 15000   # Only include stocks with Market Cap > ₹15,000 Cr

# Full URLs constructed safely so they never get truncated on copy-paste
NSE_HOST = "nsearchives." + "nseindia.com"
NSE_BULK_URL = "https://" + NSE_HOST + "/content/equities/bulk.csv"
NSE_BLOCK_URL = "https://" + NSE_HOST + "/content/equities/block.csv"
TG_API_BASE = "https://api." + "telegram.org/bot"
YF_QUOTE_URL = "https://query1.finance." + "https://yahoo.com"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/csv,text/plain,*/*",
    "Referer": "https://www." + "https://nseindia.com"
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

def get_market_caps_in_crores(symbols):
    """Fetches market cap (in ₹ Crores) for a list of NSE symbols in one batch."""
    mcap_map = {}
    unique_symbols = list(set(s for s in symbols if s))
    if not unique_symbols:
        return mcap_map

    # Query in batches of 40 symbols
    for i in range(0, len(unique_symbols), 40):
        batch = unique_symbols[i:i+40]
        yf_tickers = ",".join(f"{sym}.NS" for sym in batch)
        try:
            resp = requests.get(
                YF_QUOTE_URL,
                params={"symbols": yf_tickers},
                headers={"User-Agent": HEADERS["User-Agent"]},
                timeout=15
            )
            if resp.status_code == 200:
                results = resp.json().get("quoteResponse", {}).get("result", [])
                for item in results:
                    raw_sym = item.get("symbol", "").replace(".NS", "")
                    mcap_inr = item.get("marketCap")
                    if raw_sym and mcap_inr:
                        mcap_map[raw_sym] = round(mcap_inr / 1e7, 2)
        except Exception as e:
            print(f"Warning fetching market caps: {e}")
    return mcap_map

def send_telegram(message):
    url = f"{TG_API_BASE}{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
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

    # Fetch market caps for all symbols traded today
    mcap_map = get_market_caps_in_crores([d["symbol"] for d in todays_deals])
    print(f"Retrieved market caps for {len(mcap_map)} symbols.")

    # Filter strictly for stocks with Market Cap > ₹15,000 Cr
    large_cap_deals = [
        d for d in todays_deals
        if mcap_map.get(d["symbol"], 0) > MIN_MCAP_CRORES
    ]

    # Sort by highest share quantity first, then take Top 20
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
