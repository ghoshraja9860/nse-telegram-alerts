import csv
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

TOP_N_DEALS = 10  # Only send the Top 10 highest-quantity deals

# Full URLs constructed safely so they never get truncated on copy-paste
NSE_HOST = "nsearchives." + "nseindia.com"
NSE_BULK_URL = "https://" + NSE_HOST + "/content/equities/bulk.csv"
NSE_BLOCK_URL = "https://" + NSE_HOST + "/content/equities/block.csv"
TG_API_BASE = "https://api." + "telegram.org/bot"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/csv,text/plain,*/*",
    "Referer": "https://www." + "https://nseindia.com"
}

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

def send_telegram(message):
    url = f"{TG_API_BASE}{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"},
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
            "value_cr": round((qty * price) / 1e7, 2),
            "client": d.get("Client Name", ""),
            "symbol": d.get("Symbol", ""),
            "action": d.get("Buy/Sell", ""),
            "deal_type": d.get("dealType", "")
        })

    # Sort all of today's deals by highest share quantity first, then take Top 10
    top_deals = sorted(todays_deals, key=lambda x: x["qty"], reverse=True)[:TOP_N_DEALS]

    if top_deals:
        alerts = []
        for idx, d in enumerate(top_deals, start=1):
            emoji = "🟢 BUY" if "BUY" in d["action"].upper() else "🔴 SELL"
            alerts.append(
                f"*{idx}. {d['symbol']}* | {emoji} ({d['deal_type']})\n"
                f"📦 Qty: *{int(d['qty']):,}* shares @ ₹{d['price']}\n"
                f"💰 Value: ₹{d['value_cr']} Cr\n"
                f"👤 {d['client']}"
            )

        header = f"📊 *NSE Top {len(top_deals)} High-Quantity Deals ({ist_now.strftime('%d %b %Y')})*\n\n"
        send_telegram(header + "\n\n".join(alerts))
        print(f"Successfully sent Top {len(top_deals)} deals to Telegram.")
    else:
        print(f"No deals found for {today_str}.")

if __name__ == "__main__":
    main()
