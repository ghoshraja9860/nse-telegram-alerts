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
BSE_RSS = "https://" + ".".join(["www", "bseindia", "com"]) + "/Data/XML/InsiderTradingFeed.aspx"
TG_URL = "https://" + ".".join(["api", "telegram", "org"]) + f"/bot{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/xml, text/xml, */*",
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

def parse_rss_feed(url, exchange, ist_now):
    deals = []
    today_patterns = [
        ist_now.strftime("%d-%b-%Y").upper(),  # 22-DEC-2026
        ist_now.strftime("%d %b %Y").upper(),  # 22 DEC 2026
        ist_now.strftime("%d-%m-%Y"),          # 22-12-2026
        ist_now.strftime("%d/%m/%Y"),          # 22/12/2026
    ]
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        print(f"{exchange} RSS status: {r.status_code}, bytes: {len(r.content)}")
        if r.status_code != 200:
            return deals

        clean_xml = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", r.text)
        root = ET.fromstring(clean_xml)
        items = root.findall(".//item")
        print(f"{exchange} RSS total items: {len(items)}")

        # Print sample of first 2 items in Actions log for verification
        for idx, sample in enumerate(items[:2]):
            t = (sample.findtext("title") or "").strip()
            p = (sample.findtext("pubDate") or "").strip()
            d = (sample.findtext("description") or "").strip()[:180]
            print(f"  [{exchange} sample {idx+1}] title={t} | pubDate={p} | desc={d}")

        for item in items:
            title = (item.findtext("title") or "").strip()
            desc = (item.findtext("description") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            full_text = f"{title} | {desc} | {pub_date}"
            upper_text = full_text.upper()

            # Check if disclosed today
            if not any(pat in upper_text for pat in today_patterns):
                continue

            # Exclude disposals/sales/pledges; keep buys/acquisitions
            if any(word in upper_text for word in ["DISPOSAL", "SELL", "SALE", "PLEDGE", "REVOKE"]):
                continue
            if not any(word in upper_text for word in ["BUY", "ACQUISITION", "PURCHASE"]):
                continue
            if "MARKET" not in upper_text:
                continue

            # Extract Quantity, Value, Person, and Category flexibly
            qty_match = re.search(r"(?:NO\.?\s*OF\s*SECURITIES|QUANTITY|SHARES)\s*[:\-]\s*([\d,\.]+)", upper_text)
            val_match = re.search(r"(?:VALUE(?:\s*OF\s*SECURITY)?|AMOUNT)\s*[:\-]\s*(?:RS\.?|INR|₹)?\s*([\d,\.]+)", upper_text)
            person_match = re.search(r"(?:ACQUIRER|NAME\s*OF\s*(?:PERSON|ACQUIRER)|INSIDER)\s*[:\-]\s*([^|<\n;]+)", full_text, re.IGNORECASE)
            cat_match = re.search(r"CATEGORY\s*[:\-]\s*([^|<\n;]+)", full_text, re.IGNORECASE)

            qty = float(qty_match.group(1).replace(",", "")) if qty_match else 0.0
            val = float(val_match.group(1).replace(",", "")) if val_match else 0.0

            if val >= MIN_VALUE_INR or val == 0:
                symbol = re.split(r"[\-\|:]", title)[0].strip().upper()
                deals.append({
                    "exchange": exchange,
                    "symbol": symbol,
                    "person": person_match.group(1).strip() if person_match else "Promoter / Insider",
                    "category": cat_match.group(1).strip() if cat_match else "",
                    "qty": qty,
                    "val": val,
                    "price": round(val / qty, 2) if qty > 0 and val > 0 else 0,
                })
    except Exception as e:
        print(f"{exchange} RSS warning: {e}")
    return deals

def format_message(deals, ist_now):
    lines = [f"🟢 <b>Insider Market Buys (&ge;₹{fmt_inr(MIN_VALUE_INR)} | {ist_now.strftime('%d %b %Y')})</b>\n"]
    for i, d in enumerate(deals, 1):
        sym = html.escape(d["symbol"])
        person = html.escape(d["person"])
        cat = f" ({html.escape(d['category'])})" if d["category"] else ""
        if d["val"] > 0 and d["qty"] > 0:
            val_str = f"<code>₹{fmt_inr(d['val'])}</code> ({fmt_inr(d['qty'])} @ ₹{d['price']})"
        elif d["val"] > 0:
            val_str = f"<code>₹{fmt_inr(d['val'])}</code>"
        elif d["qty"] > 0:
            val_str = f"{fmt_inr(d['qty'])} shares"
        else:
            val_str = "Disclosed today"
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
    all_deals = parse_rss_feed(NSE_RSS, "NSE", ist_now) + parse_rss_feed(BSE_RSS, "BSE", ist_now)
    all_deals.sort(key=lambda x: x["val"], reverse=True)

    if all_deals:
        send_telegram(format_message(all_deals, ist_now))
        print(f"Sent {len(all_deals)} insider market buy deals.")
    else:
        print("No matching insider market buy deals found today.")
