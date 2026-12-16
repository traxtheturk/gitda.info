"""Build companies.json for gitda.info from SEC EDGAR.

For the largest profitable U.S. public companies (by revenue) it collects:
  * net income        - SEC XBRL "frames" API (one call covers every company)
  * employee count     - the company's latest 10-K (Human Capital section)
  * median employee pay - the company's latest proxy statement (CEO pay ratio)

Filings are cached in data/cache.json, so a monthly run only downloads
documents that are new since the last run.

Run:  SEC_USER_AGENT="gitda.info you@example.com" python3 scripts/build_companies.py
Env:  TOP_N (default 1000), MAX_FETCH (cap on new document downloads per run)
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from extract import debug_snippets, find_employees, find_median_pay, html_to_text  # noqa: E402
from ai_extract import payratio_excerpt, read_with_ai, workforce_excerpt  # noqa: E402
from exhibits import EXH_VER, proxy_exhibits, tenk_exhibits  # noqa: E402

USE_AI = bool(os.environ.get("ANTHROPIC_API_KEY"))
NI_VER = 2  # bump to re-read net income for every company
AI_VER = 1  # bump to re-ask Claude for every company

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, os.environ.get("OUTPUT", "companies.json"))
EXHIBITS = os.path.join(ROOT, "exhibits.json")  # where each figure appears in the filings (page, section, line)
VER = 6  # bump when the extractors change, so cached filings are re-read
CACHE = os.path.join(DATA, "cache.json")
REVIEW = os.path.join(DATA, "review.json")
OVERRIDES = os.path.join(DATA, "overrides.json")
VERIFIED = os.path.join(DATA, "verified.json")  # hand checks: {ticker: {date, ni, emp, med, emp_quote, med_quote}}

UA = os.environ.get("SEC_USER_AGENT", "gitda.info data pipeline admin@gitda.info")
TOP_N = int(os.environ.get("TOP_N", "1000"))
MAX_FETCH = int(os.environ.get("MAX_FETCH", "4000"))
MIN_INTERVAL = 0.13  # SEC allows 10 requests/second; stay under it

_last = [0.0]


def get(url, max_bytes=None, tries=4):
    """GET with SEC-compliant User-Agent, rate limiting and retries."""
    for attempt in range(tries):
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read(max_bytes) if max_bytes else r.read()
                return raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 * (attempt + 1))
        except Exception:  # timeouts, resets
            time.sleep(2 * (attempt + 1))
    return None


def get_json(url):
    t = get(url)
    return json.loads(t) if t else None


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def frames(concept, years, taxonomy="us-gaap", unit="USD"):
    """{cik: {"val", "end", "accn"}} keeping each company's most recent annual value."""
    best = {}
    for y in years:
        d = get_json(f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{concept}/{unit}/CY{y}.json")
        for row in (d or {}).get("data", []):
            cik = row["cik"]
            if cik not in best or row["end"] > best[cik]["end"]:
                best[cik] = {"val": row["val"], "end": row["end"], "accn": row["accn"]}
        print(f"  frames {concept} CY{y}: {len((d or {}).get('data', []))} companies", flush=True)
    return best


SUFFIX = re.compile(r"(\s*/[A-Z]{2,3}/?|\s*\([A-Z]{2}\)|\s*/|\s*&|,?\s+(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|COMPANIES|COM|LTD|LIMITED|PLC|PUBLIC|SE|N\.?V\.?|LLC|L\.?P\.?|HOLDINGS?|GROUP)\.?)+\s*$", re.I)

# Short names SEC lists in capitals that are really initials.
ACRONYMS = {"USA", "US", "UPS", "IBM", "AT&T", "HCA", "CVS", "TJX", "CSX", "GE", "HP", "LKQ", "NVR", "PPG", "PNC",
            "AES", "ABM", "ACI", "ADT", "CBRE", "CNA", "EOG", "ESAB", "ICU", "IQVIA", "ITT", "MDU", "PACS", "RLI",
            "SBA", "SLB", "CME", "CDW", "RTX", "TPG", "UDR", "UGI", "UWM", "XPO", "AGCO", "AECOM", "GP", "XM", "PC", "RPM", "PVH", "TTM"}
# Brand spellings that capitalising each word gets wrong.
BRANDS = {"APi": "APi Group", "Aptargroup": "AptarGroup", "Arcbest": "ArcBest", "Ati": "ATI", "Autonation": "AutoNation", "Autozone": "AutoZone", "Azz": "AZZ", "Bellring Brands": "BellRing Brands", "Berkley W R": "W. R. Berkley", "Biomarin Pharmaceutical": "BioMarin Pharmaceutical", "Brinks": "Brink's", "Brown Forman": "Brown-Forman", "Bunge Global SA": "Bunge", "Caci International": "CACI International", "Carmax": "CarMax", "Caseys General Stores": "Casey's General Stores", "Centerpoint Energy": "CenterPoint Energy", "Coca Cola": "Coca-Cola", "Colgate Palmolive": "Colgate-Palmolive", "Concentra Group Holdings Parent": "Concentra", "Criteo S.A": "Criteo", "Cullen/frost Bankers": "Cullen/Frost Bankers", "Curtiss Wright": "Curtiss-Wright", "Davita": "DaVita", "Dexcom": "DexCom", "Docusign": "DocuSign", "Dominos Pizza": "Domino's Pizza", "Emcor": "EMCOR", "Eqt": "EQT", "Factset Research Systems": "FactSet Research Systems", "Fti Consulting": "FTI Consulting", "Gatx": "GATX", "Geo": "GEO Group", "Heico": "HEICO", "Hni": "HNI", "Horton D R": "D.R. Horton", "Hub": "Hub Group", "Hubspot": "HubSpot", "Ies": "IES Holdings", "Idacorp": "IDACORP", "Idex": "IDEX", "Idexx Laboratories": "IDEXX Laboratories", "Jones Lang Lasalle": "Jones Lang LaSalle", "Keycorp": "KeyCorp", "Kimberly Clark": "Kimberly-Clark", "Kla": "KLA", "L3harris Technologies": "L3Harris Technologies", "Lci Industries": "LCI Industries", "Logitech International S.a": "Logitech", "Mastec": "MasTec", "Mercadolibre": "MercadoLibre", "Mid America Apartment Communities": "Mid-America Apartment Communities", "Millerknoll": "MillerKnoll", "Moodys": "Moody's", "Msci": "MSCI", "Myr": "MYR Group", "Newmarket": "NewMarket", "Nisource": "NiSource", "Nov": "NOV", "Oge Energy": "OGE Energy", "On Semiconductor": "ON Semiconductor", "Openlane": "OPENLANE", "Papa Johns International": "Papa John's International", "Park Ohio": "Park-Ohio", "Pg&e": "PG&E", "Pilgrims Pride": "Pilgrim's Pride", "Price T Rowe": "T. Rowe Price", "Prog": "PROG Holdings", "Pultegroup": "PulteGroup", "Schwab Charles": "Charles Schwab", "Sei Investments": "SEI Investments", "Sherwin Williams": "Sherwin-Williams", "Smith A O": "A. O. Smith", "Star": "Star Group", "Steris": "STERIS", "Tko": "TKO Group", "Trinet": "TriNet", "Unifirst": "UniFirst", "Unitedhealth": "UnitedHealth Group", "US Bancorp de": "U.S. Bancorp", "US Bancorp \\DE\\": "U.S. Bancorp", "V F": "VF Corporation", "Vertex Pharmaceuticals Inc / Ma": "Vertex Pharmaceuticals", "W.W. Grainger": "W. W. Grainger", "Wex": "WEX", "Yeti": "YETI", "Graham": "Graham Holdings", "Crown": "Crown Holdings", "Williams": "Williams Companies", "Andersons": "The Andersons", "Ensign": "Ensign Group", "Healthcare Services": "Healthcare Services Group", "Universal": "Universal Corporation", "Fox": "Fox Corporation",
          "Conocophillips": "ConocoPhillips", "Renaissancere": "RenaissanceRe", "Pepsico": "PepsiCo", "Ebay": "eBay",
          "Fedex": "FedEx", "Firstenergy": "FirstEnergy", "Metlife": "MetLife", "Resmed": "ResMed",
          "Pricesmart": "PriceSmart", "Scansource": "ScanSource", "Oneok": "ONEOK", "Eplus": "ePlus",
          "Costar": "CoStar", "Lowes": "Lowe's", "Kohls": "Kohl's", "Carters": "Carter's", "Taboola.com": "Taboola",
          "Nvidia": "NVIDIA", "Sirius XM": "SiriusXM", "Freeport-McMoran": "Freeport-McMoRan",
          "Mettler Toledo International": "Mettler-Toledo", "M/i Homes": "M/I Homes", "Southern": "Southern Company",
          "News": "News Corp", "Post": "Post Holdings", "Booking": "Booking Holdings", "Cooper": "Cooper Companies",
          "Alamo": "Alamo Group", "Freedom": "Freedom Holding", "Yum Brands": "Yum! Brands",
          "Amazon Com": "Amazon", "Jpmorgan Chase": "JPMorgan Chase", "Snap-On": "Snap-on",
          "Rush Enterprises Inc TX": "Rush Enterprises", "Keurig DR Pepper": "Keurig Dr Pepper", "Southern Copper": "Southern Copper"}


def clean_name(title):
    t = SUFFIX.sub("", title).strip(" ,.&")
    letters = re.sub(r"[^A-Za-z]", "", t)
    if letters.isupper():
        small = {"and", "of", "the", "for", "&", "de"}
        def word(w):
            if w.upper() in ACRONYMS or (len(w) <= 4 and not re.search(r"[AEIOUY]", w.upper())):
                return w.upper()
            if w.lower() in small:
                return w.lower()
            return "-".join(p.capitalize() for p in w.split("-"))
        t = " ".join(word(w) for w in t.split())
        t = re.sub(r"\b[A-Za-z]{1,3}&[A-Za-z]{1,3}\b", lambda m: m.group(0).upper(), t)
        t = re.sub(r"Mc([a-z])", lambda m: "Mc" + m.group(1).upper(), t)
    t = SUFFIX.sub("", t).strip(" ,.&")
    return BRANDS.get(t, t)


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def fy_label(end):
    d = dt.date.fromisoformat(end)
    return f"fiscal year ended {d.strftime('%b')} {d.year}"


def latest_filing(sub, forms):
    r = (sub or {}).get("filings", {}).get("recent", {})
    for form, acc, doc, date in zip(r.get("form", []), r.get("accessionNumber", []),
                                    r.get("primaryDocument", []), r.get("filingDate", [])):
        if form in forms:
            return {"acc": acc, "doc": doc, "date": date}
    return None


def doc_url(cik, f):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{f['acc'].replace('-', '')}/{f['doc']}"


NI_CONCEPTS = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")
ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-KT/A", "10-K405"}


def ni_from_10k(cik):
    """Net income as reported in the company's own 10-K (latest full fiscal year).
    The bulk 'frames' data can pick up a proxy statement's pay-versus-performance table,
    which some companies tag in millions without saying so (FedEx: 4433 instead of 4.433 billion).
    Companies also switch concepts over the years (Mastercard stopped using NetIncomeLoss in 2013),
    so look at every concept and take the latest year; on the same year prefer the earlier concept."""
    best = None
    for rank, concept in enumerate(NI_CONCEPTS):
        d = get_json(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/us-gaap/{concept}.json")
        for f in ((d or {}).get("units") or {}).get("USD", []):
            if f.get("form") not in ANNUAL_FORMS or not f.get("start"):
                continue
            days = (dt.date.fromisoformat(f["end"]) - dt.date.fromisoformat(f["start"])).days
            if not 330 <= days <= 380:
                continue
            key = (f["end"], -rank, f.get("filed", ""))
            if best is None or key > best[0]:
                best = (key, {"val": f["val"], "end": f["end"], "accn": f["accn"], "concept": concept})
    return best[1] if best else None


PAY_VER = 1  # bump to re-read dividends and buybacks
DIV_CONCEPTS = ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends")
BUY_CONCEPTS = ("PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity")


def annual_value(cik, concepts, end):
    """Full-year value from the 10-K's cash flow statement for the fiscal year ending `end`."""
    for concept in concepts:
        d = get_json(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/us-gaap/{concept}.json")
        best = None
        for f in ((d or {}).get("units") or {}).get("USD", []):
            if f.get("form") not in ANNUAL_FORMS or not f.get("start") or f.get("end") != end:
                continue
            days = (dt.date.fromisoformat(f["end"]) - dt.date.fromisoformat(f["start"])).days
            if 330 <= days <= 380 and (best is None or f.get("filed", "") > best.get("filed", "")):
                best = f
        if best:
            return {"val": best["val"], "accn": best["accn"], "concept": concept}
    return None


def sentence_with(snip, num):
    """The whole sentence of a pattern snippet that holds the number (snippets are cut mid-word)."""
    if not snip:
        return None
    parts = [p.strip() for p in re.split(r"(?<=[.;])\s+", snip) if p.strip()]
    hit = next((p for p in parts if num and f"{num:,}" in p), None) or max(parts, key=len)
    if parts and hit == parts[0] and not re.match(r"[A-Z0-9(\"']", hit):
        hit = hit.split(" ", 1)[-1]
    if parts and hit == parts[-1] and not hit.endswith((".", ";")):
        hit = hit.rsplit(" ", 1)[0]
    return hit


def main():
    os.makedirs(DATA, exist_ok=True)
    cache = load(CACHE, {})
    overrides = load(OVERRIDES, {})
    verified = load(VERIFIED, {})
    year = dt.date.today().year
    years = [year - 2, year - 1]

    print("1) Profit and revenue for every filer (SEC frames)", flush=True)
    ni = frames("NetIncomeLoss", years)
    rev = {}
    for concept in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"):
        for cik, v in frames(concept, years).items():
            if cik not in rev or v["end"] > rev[cik]["end"] or (v["end"] == rev[cik]["end"] and v["val"] > rev[cik]["val"]):
                rev[cik] = v

    tick = get_json("https://www.sec.gov/files/company_tickers.json") or {}
    names = {}
    for row in tick.values():
        names.setdefault(row["cik_str"], (row["title"], row["ticker"]))  # first listed ticker = primary

    pool = [c for c in rev if c in ni and c in names and ni[c]["val"] > 0
            and ni[c]["end"] >= f"{years[0]}-06-01"]
    pool.sort(key=lambda c: rev[c]["val"], reverse=True)
    pool = pool[:TOP_N]
    print(f"2) {len(pool)} largest profitable companies selected", flush=True)

    fetched, out, review, ai_cost, ai_calls = 0, [], [], 0.0, 0
    exhibits = {}
    for i, cik in enumerate(pool, 1):
        title, ticker = names[cik]
        key = str(cik)
        c = cache.setdefault(key, {})
        ov = overrides.get(ticker, {})
        if ov.get("exclude"):
            continue
        sub = get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
        tenk = latest_filing(sub, ("10-K", "10-K405", "10-KT"))
        proxy = latest_filing(sub, ("DEF 14A",))

        raw_10k = raw_px = None
        if tenk and (c.get("tenk_acc") != tenk["acc"] or c.get("ver") != VER) and fetched < MAX_FETCH:
            raw = raw_10k = get(doc_url(cik, tenk), max_bytes=25_000_000)
            fetched += 1
            txt = html_to_text(raw) if raw else ""
            hit = find_employees(txt) if txt else None
            c["emp_debug"] = None if hit else debug_snippets(txt, r"human capital|employees|team members|associates|workforce")
            c["exc_a"] = workforce_excerpt(txt)
            c["ai_ver"] = None
            c.update(tenk_acc=tenk["acc"], tenk_url=doc_url(cik, tenk), tenk_date=tenk["date"],
                     emp=hit[0] if hit else None, team=hit[1] if hit else None, emp_snip=hit[2] if hit else None)
        if proxy and (c.get("proxy_acc") != proxy["acc"] or c.get("ver") != VER) and fetched < MAX_FETCH:
            raw = raw_px = get(doc_url(cik, proxy), max_bytes=25_000_000)
            fetched += 1
            txt = html_to_text(raw) if raw else ""
            hit = find_median_pay(txt) if txt else None
            c["med_debug"] = None if hit else debug_snippets(txt, r"median", n=4)
            c["exc_b"] = payratio_excerpt(txt)
            c["ai_ver"] = None
            c.update(proxy_acc=proxy["acc"], proxy_url=doc_url(cik, proxy), proxy_date=proxy["date"],
                     med=hit[0] if hit else None, med_snip=hit[1] if hit else None)

        # profit straight from the 10-K, refreshed whenever a new 10-K appears
        def ni_current(x):
            return bool(x) and tenk and (dt.date.fromisoformat(tenk["date"]) - dt.date.fromisoformat(x["end"])).days <= 200
        if tenk and (c.get("ni_for") != tenk["acc"] or c.get("ni_ver") != NI_VER or not ni_current(c.get("ni_10k"))):
            # the SEC's data feed can lag a new filing by days, so keep retrying until the year matches
            got = ni_from_10k(cik)
            c.update(ni_for=tenk["acc"], ni_ver=NI_VER, ni_10k=got)
        if c.get("ni_10k"):
            ni[cik] = c["ni_10k"]
            end = c["ni_10k"]["end"]
            if c.get("pay_for") != end or c.get("pay_ver") != PAY_VER:
                c.update(pay_for=end, pay_ver=PAY_VER,
                         div=annual_value(cik, DIV_CONCEPTS, end), buy=annual_value(cik, BUY_CONCEPTS, end))
        elif cik in ni:
            ni[cik] = dict(ni[cik], unchecked=True)
        if ni[cik]["val"] <= 0:
            continue

        if c.get("tenk_acc") == (tenk or {}).get("acc") and c.get("proxy_acc") == (proxy or {}).get("acc"):
            c["ver"] = VER
        if USE_AI and c.get("ai_ver") != AI_VER and (c.get("exc_a") or c.get("exc_b")):
            try:
                r = read_with_ai(c.get("exc_a", ""), c.get("exc_b", ""))
                ai_cost += r["cost"]
                ai_calls += 1
                c.update(ai_ver=AI_VER, ai_emp=r["emp"], ai_emp_ok=r["emp_ok"], ai_emp_quote=r["emp_quote"],
                         ai_team=r["team"], ai_med=r["med"], ai_med_ok=r["med_ok"], ai_med_quote=r["med_quote"])
            except Exception as e:  # keep going on API errors; pattern results still apply
                print(f"   AI error for {ticker}: {e}", flush=True)
        name = ov.get("name") or clean_name(title)
        # verified AI reading first, then the pattern reading
        # a hand correction is tied to the filing it was read from; a newer filing replaces it
        ov_emp = ov.get("emp") if ov.get("emp_for") in (None, c.get("tenk_acc")) else None
        ov_med = ov.get("med") if ov.get("med_for") in (None, c.get("proxy_acc"), c.get("tenk_acc")) else None
        if not ov_med:
            ov = {k: v for k, v in ov.items() if k not in ("med_src", "med_year")}
        emp = ov_emp or (c.get("ai_emp") if c.get("ai_emp_ok") else None) or c.get("emp")
        med = ov_med or (c.get("ai_med") if c.get("ai_med_ok") else None) or c.get("med")
        emp_how = "override" if ov_emp else ("ai" if c.get("ai_emp_ok") else ("pattern" if c.get("emp") else None))
        med_how = "override" if ov_med else ("ai" if c.get("ai_med_ok") else ("pattern" if c.get("med") else None))
        ni_m = round(ni[cik]["val"] / 1e6, 1)
        problems = []
        if not emp:
            problems.append("employee count not found in 10-K")
        if not med:
            problems.append("median pay not found in proxy")
        if c.get("tenk_date") and (dt.date.fromisoformat(c["tenk_date"]) - dt.date.fromisoformat(ni[cik]["end"])).days > 200:
            problems.append("net income is older than the latest 10-K")
        if not ov_med and c.get("proxy_date") and (dt.date.today() - dt.date.fromisoformat(c["proxy_date"])).days > 600:
            problems.append("median pay is older than the latest proxy cycle")
        if ni[cik].get("unchecked"):
            problems.append("net income not found in the 10-K's own data")
        if emp and ni_m * 1e6 / emp > 3_000_000:
            problems.append("profit per employee over $3M (check headcount)")
        if emp and cik in rev and rev[cik]["val"] / emp > 5_000_000:
            problems.append("revenue per employee over $5M (check headcount)")
        if emp and emp < 500:
            problems.append("fewer than 500 employees (check headcount)")
        vchk = verified.get(ticker)
        if vchk and vchk.get("emp") == emp:  # headcount confirmed by hand: unusual ratios are real
            problems = [p for p in problems if "(check headcount)" not in p]
        if vchk and vchk.get("emp") == emp and vchk.get("med") == med and abs(vchk.get("ni", -1) - ni_m) < 0.6:
            problems = [p for p in problems if "older than" in p]  # figures confirmed by hand; staleness still counts
        # U.S. employees only: the raise is spread over the company's U.S. workforce
        us_ok = ov.get("us_emp_for") in (None, c.get("tenk_acc"))
        us_status = ov.get("us_status") if us_ok else None
        emp_us = ov.get("us_emp") if us_ok and ov.get("us_emp") else emp
        med_us = ov.get("us_med") if ov.get("us_med_for") in (None, c.get("proxy_acc"), c.get("tenk_acc")) else None
        rec = {
            "id": slug(name), "name": name, "ticker": ticker, "cik": cik,
            "fy": fy_label(ni[cik]["end"]), "ni": ni_m, "emp": emp_us,
            "empScope": "all" if us_status in ("not_reported", "north_america") else "U.S.",
            "team": ov.get("team") or (c.get("ai_team") or "").lower() or c.get("team") or "employees",
            "how": {"emp": emp_how, "med": med_how},
            "med": med_us or med, "medScope": "U.S." if med_us else "all",
            "medYear": ov.get("med_year") or (str(int(c["proxy_date"][:4]) - 1) if c.get("proxy_date") else ""),
            "medSrc": ov.get("med_src") or c.get("proxy_url", ""),
            "sources": [[f"SEC financial data: net income ${ni_m:,.0f} million ({fy_label(ni[cik]['end'])})",
                         (c["tenk_url"] if c.get("tenk_url") and ni[cik].get("accn", "").replace("-", "") in c["tenk_url"].replace("-", "")
                          else f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik)}&type=10-K")]],
        }
        # cash sent to shareholders in the same fiscal year (cash flow statement)
        ni_url = rec["sources"][0][1]
        for key, label in (("div", "dividends paid"), ("buy", "stock buybacks")):
            x = c.get(key) if c.get("pay_for") == ni[cik]["end"] else None
            if x and x["val"] > 0:
                rec[key] = round(x["val"] / 1e6, 1)
                rec["sources"].append([f"SEC financial data: {label} ${rec[key]:,.0f} million ({fy_label(ni[cik]['end'])})", ni_url])
        if emp and emp_us != emp:
            rec["empAll"] = emp
            rec["sources"].append([f"Annual report (10-K): about {emp_us:,} employees in the "
                                   + ("U.S. and Canada" if us_status == "north_america" else "U.S."), ov.get("us_src") or c.get("tenk_url", "")])
        if med_us:
            rec["medSrc"] = ov.get("us_med_src") or rec["medSrc"]
            rec["sources"].append([f"Median pay of U.S. employees: ${med_us:,}", ov.get("us_med_src") or rec["medSrc"]])
        if c.get("tenk_url"):
            rec["sources"].append([f"Annual report (10-K, filed {c['tenk_date']}): about {emp:,} {rec['team']}" if emp
                                   else f"Annual report (10-K, filed {c['tenk_date']})", c["tenk_url"]])
        # hand check: only counts while the published numbers still match what was checked
        v = verified.get(ticker)
        if v and v.get("emp") == emp and v.get("med") == med and abs(v.get("ni", -1) - ni_m) < 0.6:
            rec["verified"] = v["date"]
            rec["checks"] = [q for q in (v.get("emp_quote"), ov.get("us_quote") if us_ok else None, v.get("med_quote"), ov.get("us_med_quote") if med_us else None) if q]
        for k in ("extra", "contact", "committee", "unionized"):
            if k in ov:
                rec[k] = ov[k]
        # where each figure appears: page, section and the exact line or sentence
        if not problems:
            vq = verified.get(ticker) if rec.get("verified") else {}
            if emp_us != emp:
                emp_q, emp_src = (ov.get("us_quote") if us_ok else None), (ov.get("us_src") or c.get("tenk_url"))
            else:
                emp_q = (vq or {}).get("emp_quote") or (c.get("ai_emp_quote") if c.get("ai_emp_ok") and c.get("ai_emp") == emp else None) \
                        or sentence_with(c.get("emp_snip"), emp)
                emp_src = c.get("tenk_url")
            if med_us:
                med_q, med_src = ov.get("us_med_quote"), rec["medSrc"]
            else:
                med_q = (vq or {}).get("med_quote") or (c.get("ai_med_quote") if c.get("ai_med_ok") and c.get("ai_med") == med else None) \
                        or sentence_with(c.get("med_snip"), med)
                med_src = rec["medSrc"]
            pay = {k: c.get(k) for k in ("div", "buy")} if c.get("pay_for") == ni[cik]["end"] else {}
            ni_fact = c.get("ni_10k") if c.get("ni_10k") and rec["sources"][0][1] == c.get("tenk_url") else None
            ekey = json.dumps([EXH_VER, c.get("tenk_acc"), c.get("proxy_acc"), ni_fact, pay, emp_q, emp_src, med_q, med_src], sort_keys=True)
            if c.get("exh_key") != ekey and fetched < MAX_FETCH:
                ex = {}
                try:
                    if c.get("tenk_url"):
                        if raw_10k is None:
                            raw_10k = get(c["tenk_url"], max_bytes=25_000_000)
                            fetched += 1
                        if raw_10k:
                            ex.update(tenk_exhibits(raw_10k, c["tenk_url"], ni=ni_fact, div=pay.get("div"), buy=pay.get("buy"),
                                                    emp_quote=emp_q if emp_src == c.get("tenk_url") else None))
                    if med_q and med_src == c.get("proxy_url"):
                        if raw_px is None:
                            raw_px = get(c["proxy_url"], max_bytes=25_000_000)
                            fetched += 1
                        if raw_px:
                            ex.update(proxy_exhibits(raw_px, c["proxy_url"], med_q))
                except Exception as e:  # never let a passage lookup stop the build
                    print(f"   exhibit error for {ticker}: {e}", flush=True)
                from exhibits import frag_link
                if emp_q and "emp" not in ex and emp_src:
                    ex["emp"] = {"page": None, "sec": None, "quote": emp_q, "link": frag_link(emp_src, emp_q)}
                if med_q and "med" not in ex and med_src:
                    ex["med"] = {"page": None, "sec": None, "quote": med_q, "link": frag_link(med_src, med_q)}
                c.update(exh=ex, exh_key=ekey)
            if c.get("exh"):
                exhibits[rec["id"]] = c["exh"]
        if problems:
            review.append({"ticker": ticker, "name": name, "problems": problems,
                           "emp_snip": c.get("emp_snip"), "med_snip": c.get("med_snip"),
                           "emp_debug": c.get("emp_debug"), "med_debug": c.get("med_debug"),
                           "tenk": c.get("tenk_url"), "proxy": c.get("proxy_url")})
        else:
            out.append(rec)
        if i % 50 == 0:
            print(f"   {i}/{len(pool)} processed, {len(out)} ready, {fetched} documents downloaded", flush=True)
            with open(CACHE, "w") as f:
                json.dump(cache, f)

    out.sort(key=lambda r: r["name"])
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    with open(EXHIBITS, "w") as f:
        json.dump(exhibits, f, separators=(",", ":"))
    with open(CACHE, "w") as f:
        json.dump(cache, f)
    with open(REVIEW, "w") as f:
        json.dump({"updated": dt.date.today().isoformat(), "count": len(review), "companies": review}, f, indent=1)
    print(f"3) Wrote {len(out)} companies to {os.path.relpath(OUT, ROOT)}; {len(review)} need review (data/review.json)")
    if USE_AI:
        print(f"   Claude read {ai_calls} companies this run for ${ai_cost:.4f}")


if __name__ == "__main__":
    main()
