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

NSE_ARCHIVE = "https://" + ".".join(["nsearchives", "nseindia", "com"])
NSE_RSS = f"{NSE_ARCHIVE}/content/RSS/InsiderTrading.xml"
BSE_HOME = "https://" + ".".join(["www", "bseindia", "com"])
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

def extract_tag_value(root, keywords):
    """Find first non-empty leaf tag whose local name matches any keyword."""
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        text = (elem.text or "").strip()
        if text and any(k in tag for k in keywords):
            return text
    return ""

def get_nse_insider_deals(ist_now):
    deals = []
    today_str = ist_now.strftime("%d-%b-%Y").upper()  # e.g., 22-DEC-2026
    try:
        r = requests.get(NSE_RSS, headers=HEADERS, timeout=20)
        print(f"NSE RSS status: {r.status_code}, items fetched")
        if r.status_code != 200:
            return deals

        clean_xml = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", r.text)
        root = ET.fromstring(clean_xml)
        items = root.findall(".//item")

        today_items = []
        for item in items:
            pub_date = (item.findtext("pubDate") or "").upper()
            if today_str in pub_date:
                today_items.append(item)

        print(f"NSE disclosures filed today ({today_str}): {len(today_items)}")

        for item in today_items:
            desc = (item.findtext("description") or "").strip()
            parts = desc.split("|")
            symbol = parts[0].strip().upper() if parts else "UNKNOWN"

            # Find the WebXMLFile_*.xml filename in the pipe-separated description
            xml_file = next((p.strip() for p in parts if p.strip().endswith(".xml")), "")
            if not xml_file:
                continue

            # NSE stores insider XBRL XMLs under /corporate/xbrl/
            xml_url = f"{NSE_ARCHIVE}/corporate/xbrl/{xml_file}"
            xr = requests.get(xml_url, headers=HEADERS, timeout=15)
            if xr.status_code != 200:
                print(f"  Skipping {symbol} ({xml_file}): HTTP {xr.status_code}")
                continue

            xclean = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", xr.text)
            xroot = ET.fromstring(xclean)

            # Parse XBRL fields (supports multiple transactions inside one filing)
            tx_types = [
                (e.text or "").strip().upper()
                for e in xroot.iter()
                if "transactiontype" in e.tag.split("}")[-1].lower() and (e.text or "").strip()
            ]
            acq_modes = [
                (e.text or "").strip().upper()
                for e in xroot.iter()
                if ("modeofacquisition" in e.tag.split("}")[-1].lower() or "acquisitionmode" in e.tag.split("}")[-1].lower())
                and (e.text or "").strip()
            ]
            qtys = [
                (e.text or "").strip()
                for e in xroot.iter()
                if ("numberofsecuritiesacquired" in e.tag.split("}")[-1].lower() or "securitiesacquired" in e.tag.split("}")[-1].lower())
                and (e.text or "").strip()
            ]
            vals = [
                (e.text or "").strip()
                for e in xroot.iter()
                if ("valueofsecuritiesacquired" in e.tag.split("}")[-1].lower() or "valueofsecurity" in e.tag.split("}")[-1].lower())
                and (e.text or "").strip()
            ]
            persons = [
                (e.text or "").strip()
                for e in xroot.iter()
                if ("nameofacquirer" in e.tag.split("}")[-1].lower() or "nameoftheperson" in e.tag.split("}")[-1].lower())
                and (e.text or "").strip()
            ]
            categories = [
                (e.text or "").strip()
                for e in xroot.iter()
                if "categoryofperson" in e.tag.split("}")[-1].lower() and (e.text or "").strip()
            ]

            for idx in range(max(len(tx_types), len(vals), 1)):
                tx = tx_types[idx] if idx < len(tx_types) else (tx_types[0] if tx_types else "")
                mode = acq_modes[idx] if idx < len(acq_modes) else (acq_modes[0] if acq_modes else "")
                if "BUY" not in tx and "ACQUISITION" not in tx:
                    continue
                if "MARKET" not in mode:
                    continue

                try:
                    q = float(qtys[idx].replace(",", "")) if idx < len(qtys) else 0.0
                    v = float(vals[idx].replace(",", "")) if idx < len(vals) else 0.0
                except ValueError:
                    continue

                if v >= MIN_VALUE_INR and q > 0:
                    person = persons[idx] if idx < len(persons) else (persons[0] if persons else "Promoter / Insider")
                    cat = categories[idx] if idx < len(categories) else (categories[0] if categories else "")
                    deals.append({
                        "exchange": "NSE",
                        "symbol": symbol,
                        "person": person,
                        "category": cat,
                        "qty": q,
                        "val": v,
                        "price": round(v / q, 2),
                    })
    except Exception as e:
        print(f"NSE Insider warning: {e}")
    return deals

def get_bse_insider_deals(ist_now):
    deals = []
    date_str = ist_now.strftime("%Y%m%d")
    try:
        s = requests.Session()
        s.headers.update({
            "User-Agent": HEADERS["User-Agent"],
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": BSE_HOME,
            "Referer": f"{BSE_HOME}/corporates/Insider_Trading_new.aspx",
        })
        s.get(f"{BSE_HOME}/corporates/Insider_Trading_new.aspx", timeout=15)
        r = s.get(
            BSE_PIT,
            params={"scripcode": "", "fromdate": date_str, "todate": date_str, "segment": "Equity"},
            timeout=20,
        )
        print(f"BSE API status: {r.status_code}")
        if r.status_code == 200:
            data = r.json()
            rows = data if isinstance(data, list) else data.get("Table", [])
            print(f"BSE disclosures today: {len(rows)}")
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
