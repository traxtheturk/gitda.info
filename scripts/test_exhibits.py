"""Run the passage finder on sample filings: python3 scripts/test_exhibits.py /path/to/samples
Samples are named <TICKER>-10k.htm and <TICKER>-proxy.htm; figures come from companies.json and data/cache.json."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(__file__))
from exhibits import tenk_exhibits, proxy_exhibits
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
comp = {c["ticker"]: c for c in json.load(open(os.path.join(ROOT, "companies.json")))}
cache = json.load(open(os.path.join(ROOT, "data", "cache.json")))
d = sys.argv[1]
for fn in sorted(os.listdir(d)):
    if not fn.endswith("-10k.htm"): continue
    t = fn[:-8]; c = comp[t]; k = cache[str(c["cik"])]
    q = c.get("checks") or []
    med = next((x for x in q if "median" in x.lower()), k.get("med_snip"))
    rest = [x for x in q if x != med]
    emp = (c.get("empAll") and next((x for x in rest if "United States" in x or "U.S." in x), None)) or (rest[0] if rest else k.get("emp_snip"))
    t0 = time.time()
    a = tenk_exhibits(open(os.path.join(d, fn), encoding="utf-8", errors="replace").read(), k["tenk_url"],
                      ni=k.get("ni_10k"), div=k.get("div"), buy=k.get("buy"), emp_quote=emp)
    b = proxy_exhibits(open(os.path.join(d, t + "-proxy.htm"), encoding="utf-8", errors="replace").read(), k["proxy_url"], med)
    print(f"== {t}  ({time.time()-t0:.1f}s)")
    for key, v in {**a, **b}.items():
        print(f"  {key:4} p.{v.get('page')!s:5} {v.get('sec')!s:45.45} | {v.get('row') or v.get('quote')!s:.90} | {v.get('num','')} {v.get('unit') or ''}")
        print(f"       {v['link'][-70:]}")
