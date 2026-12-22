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
    "-1005890606242",
]
MIN_VALUE_INR = 400000        # Minimum deal value in ₹ (400000 = ₹4 Lakhs)
MIN_MCAP_CR = 15000           # Minimum Market Cap in Crores (15000 = ₹15,000 Cr)
EXCLUDE_ESOP_TRUSTS = False   # False = show all buys & tag ESOP trusts; True = hide ESOP trusts

NSE_ARCHIVE = "https://" + ".".join(["nsearchives", "nseindia", "com"])
NSE_RSS = f"{NSE_ARCHIVE}/content/RSS/InsiderTrading.xml"
SCREENER_BASE = "https://" + ".".join(["www", "screener", "in"]) + "/company"
TG_URL = "https://" + ".".join(["api", "telegram", "org"]) + f"/bot{BOT_TOKEN}/sendMessage"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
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

def fmt_short_inr(num):
    if num >= 10000000:
        return f"₹{num / 10000000:.2f} Cr"
    if num >= 100000:
        return f"₹{num / 100000:.2f} L"
    return f"₹{fmt_inr(num)}"

def get_market_cap_cr(symbol, session, cache):
    """Fetch Market Cap in ₹ Crores for an NSE symbol via Screener.in."""
    if symbol in cache:
        return cache[symbol]

    mcap_cr = None
    try:
        r = session.get(f"{SCREENER_BASE}/{symbol}/", timeout=12)
        if r.status_code == 200:
            m = re.search(
                r"Market Cap.*?<span[^>]*class=[\"']number[\"'][^>]*>\s*([\d,\.]+)\s*</span>",
                r.text,
                re.IGNORECASE | re.DOTALL,
            )
            if m:
                mcap_cr = float(m.group(1).replace(",", ""))
    except Exception as e:
        print(f"  Market cap lookup warning for {symbol}: {e}")

    cache[symbol] = mcap_cr
    return mcap_cr

def is_esop_trust(person_name):
    upper_name = re.sub(r"\s+", " ", person_name).upper()
    return any(kw in upper_name for kw in ["WELFARE TRUST", "EMPLOYEE WELFARE", "ESOP", "EMPLOYEE BENEFIT TRUST"])

def get_nse_insider_deals(ist_now):
    buys = []
    sells = []
    seen = set()
    mcap_cache = {}
    today_str = ist_now.strftime("%d-%b-%Y").upper()  # e.g., 22-DEC-2026

    web_session = requests.Session()
    web_session.headers.update(HEADERS)

    try:
        r = requests.get(NSE_RSS, headers=HEADERS, timeout=20)
        if r.status_code != 200:
            return buys, sells

        clean_xml = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", r.text)
        root = ET.fromstring(clean_xml)
        items = root.findall(".//item")

        today_items = [
            item for item in items
            if today_str in (item.findtext("pubDate") or "").upper()
        ]

        for item in today_items:
            desc = (item.findtext("description") or "").strip()
            parts = desc.split("|")
            symbol = parts[0].strip().upper() if parts else "UNKNOWN"

            xml_file = next((p.strip() for p in parts if p.strip().endswith(".xml")), "")
            if not xml_file:
                continue

            xml_url = f"{NSE_ARCHIVE}/corporate/xbrl/{xml_file}"
            xr = requests.get(xml_url, headers=HEADERS, timeout=15)
            if xr.status_code != 200:
                continue

            xclean = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#\d+;)", "&amp;", xr.text)
            xroot = ET.fromstring(xclean)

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
                if (
                    "numberofsecuritiesacquired" in e.tag.split("}")[-1].lower()
                    or "numberofsecuritiesdisposed" in e.tag.split("}")[-1].lower()
                    or "securitiesacquired" in e.tag.split("}")[-1].lower()
                )
                and (e.text or "").strip()
            ]
            vals = [
                (e.text or "").strip()
                for e in xroot.iter()
                if (
                    "valueofsecuritiesacquired" in e.tag.split("}")[-1].lower()
                    or "valueofsecuritiesdisposed" in e.tag.split("}")[-1].lower()
                    or "valueofsecurity" in e.tag.split("}")[-1].lower()
                )
                and (e.text or "").strip()
            ]
            persons = [
                (e.text or "").strip()
                for e in xroot.iter()
                if ("nameofacquirer" in e.tag.split("}")[-1].lower() or "nameoftheperson" in e.tag.split("}")[-1].lower())
                and (e.text or "").strip()
            ]

            for idx in range(max(len(tx_types), len(vals), 1)):
                tx = tx_types[idx] if idx < len(tx_types) else (tx_types[0] if tx_types else "")
                mode = acq_modes[idx] if idx < len(acq_modes) else (acq_modes[0] if acq_modes else "")

                # Keep only Open Market transactions
                if "MARKET" not in mode:
                    continue

                is_buy = ("BUY" in tx or "ACQUISITION" in tx)
                is_sell = ("SELL" in tx or "DISPOSAL" in tx)
                if not is_buy and not is_sell:
                    continue

                try:
                    q = float(qtys[idx].replace(",", "")) if idx < len(qtys) else 0.0
                    v = float(vals[idx].replace(",", "")) if idx < len(vals) else 0.0
                except ValueError:
                    continue

                if v >= MIN_VALUE_INR and q > 0:
                    raw_person = persons[idx] if idx < len(persons) else (persons[0] if persons else "Promoter / Insider")
                    person = re.sub(r"\s+", " ", raw_person).strip()
                    esop_flag = is_esop_trust(person)

                    if EXCLUDE_ESOP_TRUSTS and esop_flag:
                        continue

                    side = "BUY" if is_buy else "SELL"
                    dedup_key = (side, symbol, person.upper(), int(round(q)), int(round(v)))
                    if dedup_key in seen:
                        continue
                    seen.add(dedup_key)

                    mcap_cr = get_market_cap_cr(symbol, web_session, mcap_cache)
                    print(f"  [{side}] {symbol}: val=₹{fmt_inr(v)} | MCap={f'₹{int(round(mcap_cr)):,} Cr' if mcap_cr else 'N/A'}")

                    if mcap_cr is not None and mcap_cr >= MIN_MCAP_CR:
                        record = {
                            "symbol": symbol,
                            "person": person,
                            "val": v,
                            "mcap_cr": mcap_cr,
                            "is_esop": esop_flag,
                        }
                        if is_buy:
                            buys.append(record)
                        else:
                            sells.append(record)
    except Exception as e:
        print(f"NSE Insider warning: {e}")

    return buys, sells

def send_section(deals, title_prefix, ist_now):
    if not deals:
        return
    deals.sort(key=lambda x: x["val"], reverse=True)
    chunk_size = 25
    total_chunks = (len(deals) + chunk_size - 1) // chunk_size

    for chunk_idx in range(total_chunks):
        batch = deals[chunk_idx * chunk_size : (chunk_idx + 1) * chunk_size]
        part_label = f" ({chunk_idx + 1}/{total_chunks})" if total_chunks > 1 else ""
        lines = [
            f"{title_prefix} (MCap &ge;₹{MIN_MCAP_CR:,} Cr | {ist_now.strftime('%d %b %Y')}){part_label}</b>\n"
        ]
        for offset, d in enumerate(batch, 1):
            rank = chunk_idx * chunk_size + offset
            sym = html.escape(d["symbol"])
            person = html.escape(d["person"])
            tag = " <code>[ESOP Trust]</code>" if d.get("is_esop") else ""
            mcap_str = f"₹{int(round(d['mcap_cr'])):,} Cr"
            lines.append(
                f"{rank}. <b>{sym}</b> (MCap: {mcap_str}) — <code>{fmt_short_inr(d['val'])}</code> (₹{fmt_inr(d['val'])})\n"
                f"    👤 {person}{tag}"
            )

        msg = "\n\n".join(lines)
        for cid in CHAT_IDS:
            if not cid or cid.startswith("YOUR_"):
                continue
            r = requests.post(TG_URL, json={"chat_id": cid, "text": msg, "parse_mode": "HTML"}, timeout=15)
            if not r.ok:
                print(f"Telegram Error for {cid}: {r.text}")

def main():
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    buys, sells = get_nse_insider_deals(ist_now)

    if buys:
        send_section(buys, "🟢 <b>Insider Market Buys", ist_now)
    if sells:
        send_section(sells, "🔴 <b>Insider Market Sells", ist_now)

    if buys or sells:
        print(f"Sent {len(buys)} Market Buys and {len(sells)} Market Sells.")
    else:
        print(f"No matching insider market buys/sells (MCap >= ₹{MIN_MCAP_CR:,} Cr) found today.")

if __name__ == "__main__":
    main()
