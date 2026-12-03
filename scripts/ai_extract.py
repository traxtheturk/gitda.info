"""Read company filings with Claude and verify the answer against the filing.

Used two ways:
  * by build_companies.py, for every company in the monthly run
  * on its own, to test one or more companies:
      ANTHROPIC_API_KEY=... SEC_USER_AGENT="gitda.info you@example.com" \
          python3 scripts/ai_extract.py TSCO,HD

Claude gets two short excerpts (the 10-K workforce passage and the proxy's
CEO pay ratio passage) and returns the employee count and median pay, each
with the exact sentence it came from. A figure counts as verified only if
that sentence is really in the filing and really contains the number.
"""
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from extract import find_employees, find_median_pay, html_to_text  # noqa: E402

MODEL = os.environ.get("AI_MODEL", "claude-haiku-5-5")
PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens (Haiku 5.5, prompts under 100K tokens)

PROMPT = """You are reading excerpts from a U.S. public company's SEC filings.

Excerpt A (annual report, workforce section):
<<<A
{a}
A>>>

Excerpt B (proxy statement, CEO pay ratio section):
<<<B
{b}
B>>>

Answer with JSON only, no other text:
{{
  "employees": total number of people the company employs (all full-time and part-time combined; if given in parts, add them; convert "2.1 million" to 2100000), or null,
  "employees_quote": the exact sentence from Excerpt A containing that figure, copied character for character,
  "team_word": the word the company uses for its workforce, such as "employees", "associates" or "team members",
  "median_pay": the annual total compensation of the median employee from the CEO pay ratio disclosure, as a whole number of dollars (not the CEO's pay, not a peer-group or director figure), or null,
  "median_quote": the exact sentence from Excerpt B containing that figure, copied character for character
}}
If a figure is not in the excerpt, use null. Do not guess."""

HEADCOUNT = (r"\d{1,3}(?:,\d{3})+\s+(?:full|part|team|employ|associat|people|persons|colleague|worker)|"
             r"\d(?:\.\d)?\s+million\s+(?:employ|associat|people|persons)|"
             r"workforce (?:of|was|totaled|consisted of|included) (?:approximately |about )?\d")
MEDPAY = r"median[^$]{0,400}\$\s?\d"


def best_window(text, key, score_words, width):
    """The `width`-character slice starting at an occurrence of `key` that
    best matches `score_words` (skips tables of contents and notes)."""
    best, best_score = "", -1
    for m in re.finditer(key, text, re.I):
        w = text[m.start(): m.start() + width]
        score = sum(len(re.findall(p, w, re.I)) for p in score_words)
        if score > best_score:
            best, best_score = w, score
    return best


def workforce_excerpt(text):
    return best_window(text, r"human capital|our people|our workforce|our team|employees",
                       [HEADCOUNT, HEADCOUNT, HEADCOUNT, r"human capital", r"as of [A-Z][a-z]+ \d"], 7000)


def payratio_excerpt(text):
    return best_window(text, r"pay ratio|median",
                       [MEDPAY, MEDPAY, MEDPAY, r"pay ratio", r"annual total compensation"], 5000)


def squash(s):
    s = re.sub(r"[​‌‍﻿\xa0]", " ", s or "")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"\$\s+", "$", s)
    return re.sub(r"\s+", " ", s).strip()


def verify(quote, source, number):
    """True if the quote is in the source text and the number is in the quote
    (or, for tables, right after it in the source). Accepts "26,000 full-time
    and 26,000 part-time" when the parts add up to the number."""
    if not quote or not number:
        return False

    def nospace(x):
        return re.sub(r"\s+", "", squash(x)).lower()

    q, src = nospace(quote), nospace(source)
    pos = src.find(q[:150])
    if pos == -1:
        return False

    def has(txt):
        forms = {f"{number:,}", str(number)}
        if number >= 1_000_000:
            forms.add(f"{number / 1e6:g}million")
        if any(f in txt for f in forms):
            return True
        parts = [int(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+", txt)]
        return any(parts[i] + parts[j] == number for i in range(len(parts)) for j in range(i + 1, len(parts)))

    return has(q) or has(src[pos: pos + len(q) + 60])


def ask_claude(prompt):
    body = json.dumps({"model": MODEL, "max_tokens": 2000,
                       "system": "You extract figures from SEC filings. Reply with a single JSON object and nothing else.",
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
        "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.load(r)
    text = "".join(b.get("text", "") for b in out.get("content", []))
    m = re.search(r"\{.*\}", text, re.S)
    try:
        parsed = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        parsed = {}
    return parsed, out.get("usage", {}), out.get("stop_reason"), text[:3000]


def _int(v):
    try:
        return int(str(v).replace(",", "")) if v not in (None, "", "null") else None
    except ValueError:
        return None


def read_with_ai(a, b):
    """Ask Claude for both figures from the two excerpts and verify them."""
    answer, usage, stop, raw = ask_claude(PROMPT.format(a=a, b=b))
    tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    emp, med = _int(answer.get("employees")), _int(answer.get("median_pay"))
    return {
        "emp": emp, "emp_ok": verify(answer.get("employees_quote"), a, emp) if emp else False,
        "emp_quote": answer.get("employees_quote"), "team": answer.get("team_word"),
        "med": med, "med_ok": verify(answer.get("median_quote"), b, med) if med else False,
        "med_quote": answer.get("median_quote"),
        "tokens_in": tin, "tokens_out": tout, "cost": tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT,
        "stop_reason": stop, "raw": raw,
    }


def main(ticker):
    from build_companies import ROOT, doc_url, get, get_json, latest_filing
    ticker = ticker.upper()
    tick = get_json("https://www.sec.gov/files/company_tickers.json") or {}
    row = next((r for r in tick.values() if r["ticker"].upper() == ticker), None)
    if not row:
        print(f"Ticker {ticker} not found at the SEC")
        return
    cik = row["cik_str"]
    sub = get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    tenk = latest_filing(sub, ("10-K", "10-KT"))
    proxy = latest_filing(sub, ("DEF 14A",))
    a_text = html_to_text(get(doc_url(cik, tenk)) or "") if tenk else ""
    b_text = html_to_text(get(doc_url(cik, proxy)) or "") if proxy else ""
    a, b = workforce_excerpt(a_text), payratio_excerpt(b_text)
    r = read_with_ai(a, b)
    pat_emp, pat_med = find_employees(a_text), find_median_pay(b_text)
    result = {
        "ticker": ticker, "name": row["title"], "model": MODEL,
        "employees": r["emp"], "employees_verified": r["emp_ok"], "employees_quote": r["emp_quote"],
        "team_word": r["team"],
        "median_pay": r["med"], "median_verified": r["med_ok"], "median_quote": r["med_quote"],
        "pattern_employees": pat_emp[0] if pat_emp else None, "pattern_median": pat_med[0] if pat_med else None,
        "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"], "cost_usd": round(r["cost"], 6),
        "stop_reason": r["stop_reason"], "model_reply": r["raw"],
        "excerpt_a_start": squash(a)[:1500], "excerpt_b_start": squash(b)[:800],
        "tenk_url": doc_url(cik, tenk) if tenk else None, "proxy_url": doc_url(cik, proxy) if proxy else None,
    }
    print(json.dumps({k: v for k, v in result.items() if k not in ("model_reply", "excerpt_a_start", "excerpt_b_start")}, indent=2))
    print(f"Cost of this company: ${r['cost']:.5f}. At this rate 1,000 companies would cost about ${r['cost'] * 1000:.2f}.\n")
    os.makedirs(os.path.join(ROOT, "data", "ai-test"), exist_ok=True)
    with open(os.path.join(ROOT, "data", "ai-test", f"{ticker}.json"), "w") as f:
        json.dump(result, f, indent=2)


if __name__ == "__main__":
    for t in (sys.argv[1:] or ["TSCO"]):
        for one in re.split(r"[,\s]+", t):
            if one:
                main(one)
