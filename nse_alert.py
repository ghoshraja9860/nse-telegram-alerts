import csv
import os
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

# Customize your list of Big Players / Institutions (case-insensitive)
BIG_PLAYERS = [
    "KEDIA", "KACHOLIA", "JHUNJHUNWALA", "KHANNA", "DAMANI",
    "PORINJU", "MUKUL AGRAWAL", "QUANT", "NIPPON", "HDFC MUTUAL",
    "SBI MUTUAL", "ICICI PRUDENTIAL", "MOTILAL OSWAL", "GQG",
    "GOLDMAN", "MORGAN STANLEY", "BLACKROCK", "VANGUARD", "NOMURA",
    "MIRAE", "FRANKLIN", "CARNELIAN", "PEAK XV", "SEQUOIA"
]

MIN_DEAL_CRORES = 10  # Alert on any deal >= ₹10 Crore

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
            else:
                print(f"{deal_type} unexpected content preview: {resp.text[:120]}")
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
    print(f"Fetched {len(deals)} actual deals from NSE archives.")

    alerts = []
    for d in deals:
        deal_date = d.get("Date", "").upper()
        if deal_date and deal_date != today_str:
            continue

        client = d.get("Client Name", "")
        symbol = d.get("Symbol", "")
        action = d.get("Buy/Sell", "")
        deal_type = d.get("dealType", "")

        try:
            qty = float(d.get("Quantity Traded", "0").replace(",", ""))
            price = float(d.get("Trade Price / Wght. Avg. Price", "0").replace(",", ""))
        except ValueError:
            continue

        value_cr = round((qty * price) / 1e7, 2)
        is_big_player = any(name in client.upper() for name in BIG_PLAYERS)

        if is_big_player or value_cr >= MIN_DEAL_CRORES:
            emoji = "🟢 BUY" if "BUY" in action.upper() else "🔴 SELL"
            alerts.append(
                f"{emoji} ({deal_type}) | *{symbol}*\n"
                f"👤 {client}\n"
                f"💰 ₹{value_cr} Cr ({int(qty):,} shares @ ₹{price})"
            )

    if alerts:
        header = f"📊 *NSE Big Player Deals ({ist_now.strftime('%d %b %Y')})*\n\n"
        for i in range(0, len(alerts), 15):
            chunk = "\n\n".join(alerts[i:i+15])
            send_telegram(header + chunk if i == 0 else chunk)
        print(f"Successfully sent {len(alerts)} alerts to Telegram.")
    else:
        print(f"No matching big player deals found for {today_str}.")

if __name__ == "__main__":
    main()
