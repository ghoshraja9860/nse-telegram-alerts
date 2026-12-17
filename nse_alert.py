import os
import requests

BOT_TOKEN = os.environ.get("AAHxAE6iIeceBwiSuxn3_SIqVIiRHDtICgo")
CHAT_ID = os.environ.get("9180826621")

BIG_PLAYERS = [
    "KEDIA", "KACHOLIA", "JHUNJHUNWALA", "KHANNA", "DAMANI",
    "PORINJU", "MUKUL AGRAWAL", "QUANT", "NIPPON", "HDFC MUTUAL",
    "SBI MUTUAL", "ICICI PRUDENTIAL", "MOTILAL OSWAL", "GQG",
    "GOLDMAN", "MORGAN STANLEY", "BLACKROCK", "VANGUARD", "NOMURA"
]

MIN_DEAL_CRORES = 10

def get_nse_large_deals():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://nseindia.com"
    }
    session = requests.Session()
    session.get("https://nseindia.com", headers=headers, timeout=15)
    response = session.get(
        "https://nseindia.com",
        headers=headers,
        timeout=15
    )
    response.raise_for_status()
    return response.json()

def send_telegram(message):
    url = f"https://telegram.org{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"},
        timeout=15
    )
    response.raise_for_status()

def main():
    data = get_nse_large_deals()
    deals = data.get("BULK_DEALS_DATA", []) + data.get("BLOCK_DEALS_DATA", [])
    alerts = []

    for d in deals:
        client = d.get("clientName", "").upper()
        symbol = d.get("symbol", "")
        action = d.get("buySell", "")
        qty = float(d.get("qty", 0))
        price = float(d.get("watp", 0))
        value_cr = round((qty * price) / 1e7, 2)

        is_big_player = any(name in client for name in BIG_PLAYERS)
        if is_big_player or value_cr >= MIN_DEAL_CRORES:
            emoji = "🟢 BUY" if "BUY" in action.upper() else "🔴 SELL"
            alerts.append(
                f"{emoji} | *{symbol}*\n"
                f"👤 {d.get('clientName')}\n"
                f"💰 ₹{value_cr} Cr ({int(qty):,} shares @ ₹{price})"
            )

    if alerts:
        header = "📊 *NSE Big Player Deals Today*\n\n"
        for i in range(0, len(alerts), 15):
            chunk = "\n\n".join(alerts[i:i+15])
            send_telegram(header + chunk if i == 0 else chunk)
    else:
        print("No matching big player deals found today.")

if __name__ == "__main__":
    main()
