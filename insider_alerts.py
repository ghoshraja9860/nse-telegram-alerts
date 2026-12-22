import html
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
import requests

# --- CONFIGURATION ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN")
CHAT_IDS = [
    os.environ.get("CHAT_ID", "YOUR_CHAT_ID"),
    # "-1009876543210",  # Optional: Add more channel/group IDs here
]
MIN_VALUE_INR = 400000  # Minimum deal value in ₹ (400000 = ₹4 Lakhs)

NSE_RSS = "https://" + ".".join(["nsearchives", "nseindia", "com"]) + "/content/RSS/InsiderTrading.xml"
BSE_PIT = "https://" + ".".join(["api", "bseindia", "com"]) + "/BseIndiaAPI/api/InsiderTrading/w"
TG_URL = "https://" + ".".join(["api", "telegram", "org"]) + f"/bot{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*",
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

def get_nse_insider_rss(ist_now):
    deals = []
    today_patterns = [
        ist_now.strftime("%d-%b-%Y").upper(),  # 22-DEC-2026
        ist_now.strftime("%d %b %Y").upper(),  # 22 DEC 2026
        ist_now.strftime("%d-%m-%Y"),          # 22-12-2026
    ]
    try:
        r = requests.get(NSE_RSS, headers=HEADERS, timeout=20)
        print(f"NSE RSS status: {r.status_code}, bytes: {len(r.content)}")
        if r.status_code != 200:
            return deals

        # Fix unescaped '&' characters in NSE XML (e.g., M&M) before parsing
        clean_xml = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", r.text)
        root = ET.fromstring(clean_xml)
        items = root.findall(".//item")
        print(f"NSE RSS total items in feed: {len(items)}")

        for item in items:
            title = (item.findtext("title") or "").strip()
            desc = (item.findtext("description") or "").strip()
            pub_date = (item.findtext("pubDate") or "").upper()
            combined = f"{title} | {desc} | {pub_date}".upper()

            # Check if disclosed today
            if not any(p in combined for p in today_patterns):
                continue

            # Filter for Market Buy / Acquisition
            if "BUY" not in combined and "ACQUISITION" not in combined:
                continue
            if "MARKET" not in combined:
                continue

            qty_match = re.search(r"NO\.?\s*OF\s*SECURITIES\s*[:\-]\s*([\d,\.]+)", combined)
            val_match = re.search(r"VALUE\s*(?:OF\s*SECURITY)?\s*[:\-]\s*([\d,\.]+)", combined)
            person_match = re.search(r"(?:ACQUIRER|NAME\s*OF\s*PERSON)\s*[:\-]\s*([^|<\n]+)", f"{title} | {desc}", re.IGNORECASE)
            cat_match = re.search(r"CATEGORY\s*[:\-]\s*([^|<\n]+)", f"{title} | {desc}", re.IGNORECASE)

            qty = float(qty_match.group(1).replace(",", "")) if qty_match else 0.0
            val = float(val_match.group(1).replace(",", "")) if val_match else 0.0

            if val >= MIN_VALUE_INR or (val == 0 and qty > 0):
                deals.append({
                    "exchange": "NSE",
                    "symbol": title.split("-")[0].strip().upper(),
                    "person": person_match.group(1).strip() if person_match else "Insider / Promoter",
                    "category": cat_match.group(1).strip() if cat_match else "",
                    "qty": qty,
                    "val": val,
                    "price": round(val / qty, 2) if qty > 0 and val > 0 else 0,
                })
    except Exception as e:
        print(f"NSE RSS warning: {e}")
    return deals

def get_bse_insider(ist_now):
    deals = []
    date_str = ist_now.strftime("%Y%m%d")
    bse_headers = {
        "User-Agent": HEADERS["User-Agent"],
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://" + ".".join(["www", "bseindia", "com"]),
        "Referer": "https://" + ".".join(["www", "bseindia", "com"]) + "/",
    }
    try:
        r = requests.get(
            BSE_PIT,
            params={"scripcode": "", "fromdate": date_str, "todate": date_str, "segment": "Equity"},
            headers=bse_headers,
            timeout=20,
        )
        print(f"BSE API status: {r.status_code}, bytes: {len(r.content)}")
        if r.status_code == 200:
            data = r.json()
            rows = data if isinstance(data, list) else data.get("Table", [])
            print(f"BSE total rows today: {len(rows)}")
            for item in rows:
                tx_type = str(item.get("MODE", item.get("TransactionType", ""))).upper()
                acq_mode = str(item.get("ACQ_MODE", item.get("ModeOfAcquisition", ""))).upper()
                if "BUY" not in tx_type and "ACQUISITION" not in tx_type:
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
        val_str = f"<code>₹{fmt_inr(d['val'])}</code> ({fmt_inr(d['qty'])} @ ₹{d['price']})" if d["val"] > 0 else f"{fmt_inr(d['qty'])} shares"
        lines.append(
            f"{i}. <b>{sym}</b> [{d['exchange']}]\n"
            f"   • Value: {val_str}\n"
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
    nse_deals = get_nse_insider_rss(ist_now)
    bse_deals = get_bse_insider(ist_now)
    all_deals = nse_deals + bse_deals
    all_deals.sort(key=lambda x: x["val"], reverse=True)

    if all_deals:
        send_telegram(format_message(all_deals, ist_now))
        print(f"Sent {len(all_deals)} insider market buy deals.")
    else:
        print("No matching insider market buy deals found today.")
