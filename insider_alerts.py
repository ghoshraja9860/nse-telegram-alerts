import html
import os
from datetime import datetime, timezone, timedelta
import requests

# --- CONFIGURATION ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")
CHAT_IDS = [
    os.environ.get("CHAT_ID", "YOUR_CHAT_ID"),
    # "-1009876543210",  # Optional: Add more channel/group IDs here
]
MIN_VALUE_INR = 400000  # Minimum deal value in ₹ (e.g., 400000 = ₹4 Lakhs)

NSE_HOME = "https://nseindia.com"
NSE_PIT = f"{NSE_HOME}/api/corporates-pit"
BSE_PIT = "https://bseindia.com"
TG_URL = f"https://telegram.org{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": f"{NSE_HOME}/",
}

def fmt_inr(num):
    s = str(int(round(num)))
    if len(s) <= 3:
        return s
    last3, rest, parts = s[-3:], s[:-3], []
    while len(rest) > 2:
        parts.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        parts.append(rest)
    return ",".join(reversed(parts)) + "," + last3

def get_nse_insider(ist_now):
    deals = []
    date_str = ist_now.strftime("%d-%m-%Y")
    try:
        s = requests.Session()
        s.get(NSE_HOME, headers=HEADERS, timeout=12)
        r = s.get(
            NSE_PIT,
            params={"index": "equities", "from_date": date_str, "to_date": date_str},
            headers={**HEADERS, "Accept": "application/json"},
            timeout=15,
        )
        if r.status_code == 200:
            for item in r.json().get("data", []):
                tx_type = str(item.get("tdpTransactionType", "")).upper()
                mode = str(item.get("acqMode", "")).upper()
                # Filter for Market Buy only
                if "BUY" not in tx_type or "MARKET" not in mode:
                    continue
                try:
                    qty = float(str(item.get("secAcq", "0")).replace(",", ""))
                    val = float(str(item.get("secVal", "0")).replace(",", ""))
                    if qty > 0 and val >= MIN_VALUE_INR:
                        deals.append({
                            "exchange": "NSE",
                            "symbol": str(item.get("symbol", "")).strip().upper(),
                            "person": str(item.get("acqName", "")).strip(),
                            "category": str(item.get("personCategory", "")).strip(),
                            "qty": qty,
                            "val": val,
                            "price": round(val / qty, 2),
                        })
                except ValueError:
                    continue
    except Exception as e:
        print(f"NSE Insider warning: {e}")
    return deals

def get_bse_insider(ist_now):
    deals = []
    date_str = ist_now.strftime("%Y%m%d")
    bse_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "application/json",
        "Referer": "https://bseindia.com",
    }
    try:
        r = requests.get(
            BSE_PIT,
            params={"scripcode": "", "fromdate": date_str, "todate": date_str, "segment": "Equity"},
            headers=bse_headers,
            timeout=15,
        )
        if r.status_code == 200:
            data = r.json()
            rows = data if isinstance(data, list) else data.get("Table", [])
            for item in rows:
                tx_type = str(item.get("MODE", item.get("TransactionType", ""))).upper()
                acq_mode = str(item.get("ACQ_MODE", item.get("ModeOfAcquisition", ""))).upper()
                # Filter for Market Buy only
                if ("BUY" not in tx_type and "ACQUISITION" not in tx_type):
                    continue
                if acq_mode and "MARKET" not in acq_mode:
                    continue
                comp = (
                    str(item.get("COMP_NAME", item.get("Company", "")))
                    .replace("LIMITED", "")
                    .replace("Limited", "")
                    .replace("LTD.", "")
                    .replace("-$", "")
                    .strip()
                )
                try:
                    qty = float(str(item.get("NO_OF_SEC", item.get("Quantity", "0"))).replace(",", ""))
                    val = float(str(item.get("VALUE", item.get("Value", "0"))).replace(",", ""))
                    if qty > 0 and val >= MIN_VALUE_INR:
                        deals.append({
                            "exchange": "BSE",
                            "symbol": comp,
                            "person": str(item.get("ACQ_NAME", item.get("PersonName", ""))).strip(),
                            "category": str(item.get("CATEGORY", item.get("PersonCategory", ""))).strip(),
                            "qty": qty,
                            "val": val,
                            "price": round(val / qty, 2),
                        })
                except ValueError:
                    continue
    except Exception as e:
        print(f"BSE Insider warning: {e}")
    return deals

def format_message(deals, ist_now):
    lines = [f"🟢 <b>Insider Market Buys (&ge;₹{fmt_inr(MIN_VALUE_INR)} | {ist_now.strftime('%d %b %Y')})</b>\n"]
    for i, d in enumerate(deals, 1):
        sym = html.escape(d["symbol"])
        person = html.escape(d["person"])
        cat = f" ({html.escape(d['category'])})" if d["category"] else ""
        lines.append(
            f"{i}. <b>{sym}</b> [{d['exchange']}]\n"
            f"   • Value: <code>₹{fmt_inr(d['val'])}</code> ({fmt_inr(d['qty'])} @ ₹{d['price']})\n"
            f"   • Person: <code>{person}</code>{cat}"
        )
    return "\n\n".join(lines)

def send_telegram(msg):
    for cid in CHAT_IDS:
        if not cid or cid.startswith("YOUR_"):
            continue
        r = requests.post(TG_URL, json={"chat_id": cid, "text": msg, "parse_mode": "HTML"}, timeout=15)
        if not r.ok:
            print(f"Telegram Error for {cid}: {r.text}")

if __name__ == "__main__":
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    all_deals = get_nse_insider(ist_now) + get_bse_insider(ist_now)
    # Sort largest deal value first
    all_deals.sort(key=lambda x: x["val"], reverse=True)

    if all_deals:
        send_telegram(format_message(all_deals, ist_now))
        print(f"Sent {len(all_deals)} insider market buy deals.")
    else:
        print("No matching insider market buy deals found today.")
