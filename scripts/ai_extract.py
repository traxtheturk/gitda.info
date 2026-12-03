"""Read one company's filings with Claude and check the answer.

  ANTHROPIC_API_KEY=... SEC_USER_AGENT="gitda.info you@example.com" \
      python3 scripts/ai_extract.py TSCO

Finds the company's latest 10-K and proxy statement, cuts out the Human
Capital passage and the CEO pay ratio passage, and asks Claude for the
employee count and median employee pay, each with the exact sentence it
came from. The script then confirms that the sentence really is in the
filing and that the number really is in the sentence. Prints the result,
the tokens used and the cost, and saves data/ai-test/<TICKER>.json.
"""
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from build_companies import ROOT, doc_url, get, get_json, latest_filing  # noqa: E402
from extract import find_employees, find_median_pay, html_to_text  # noqa: E402

MODEL = os.environ.get("AI_MODEL", "claude-haiku-5-5")
PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens (Haiku 5.5, prompts under 100K tokens)


def best_window(text, key, score_words, width):
    """The `width`-character slice starting at an occurrence of `key` that
    mentions the most `score_words` (skips tables of contents)."""
    best, best_score = "", -1
    for m in re.finditer(key, text, re.I):
        w = text[m.start(): m.start() + width]
        score = sum(len(re.findall(p, w, re.I)) for p in score_words)
        if score > best_score:
            best, best_score = w, score
    return best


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
    usage = dict(out.get("usage", {}), stop_reason=out.get("stop_reason"), raw=text[:3000])
    return parsed, usage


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


def squash(s):
    s = re.sub(r"[\u200b\u200c\u200d\ufeff\xa0]", " ", s or "")
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"\$\s+", "$", s)
    return re.sub(r"\s+", " ", s).strip()


def verify(quote, source, number):
    """True if the quote is in the source text and contains the number."""
    q, src = squash(quote), squash(source)
    if not q or not number:
        return False
    nospace = lambda x: re.sub(r"\s+", "", x).lower()
    in_source = nospace(q)[:150] in nospace(src)
    digits = re.sub(r"[^\d.]", " ", q)
    forms = {f"{number:,}", str(number)}
    if number >= 1_000_000:
        forms.add(f"{number / 1e6:g}")
    has_number = any(f in q for f in forms) or str(number) in digits.replace(" ", "")
    # splits like "26,000 full-time and 26,000 part-time": accept if the parts add up
    parts = [int(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+|\d{4,7}", q)]
    if not has_number and len(parts) >= 2 and sum(parts[:2]) == number:
        has_number = True
    return in_source and has_number


def main(ticker):
    ticker = ticker.upper()
    tick = get_json("https://www.sec.gov/files/company_tickers.json") or {}
    row = next((r for r in tick.values() if r["ticker"].upper() == ticker), None)
    if not row:
        sys.exit(f"Ticker {ticker} not found at the SEC")
    cik = row["cik_str"]
    sub = get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
    tenk = latest_filing(sub, ("10-K", "10-KT"))
    proxy = latest_filing(sub, ("DEF 14A",))
    print(f"{row['title']} ({ticker})\n  10-K:  {doc_url(cik, tenk) if tenk else 'none'}\n  Proxy: {doc_url(cik, proxy) if proxy else 'none'}")

    a_text = html_to_text(get(doc_url(cik, tenk)) or "") if tenk else ""
    b_text = html_to_text(get(doc_url(cik, proxy)) or "") if proxy else ""
    headcount = (r"\d{1,3}(?:,\d{3})+\s+(?:full|part|team|employ|associat|people|persons|colleague|worker)|"
                 r"\d(?:\.\d)?\s+million\s+(?:employ|associat|people|persons)|"
                 r"workforce (?:of|was|totaled|consisted of|included) (?:approximately |about )?\d")
    a = best_window(a_text, r"human capital|our people|our workforce|our team|employees",
                    [headcount, headcount, headcount, r"human capital", r"as of [A-Z][a-z]+ \d"], 7000)
    medpay = r"median[^$]{0,400}\$\s?\d"
    b = best_window(b_text, r"pay ratio|median", [medpay, medpay, medpay, r"pay ratio", r"annual total compensation"], 5000)

    answer, usage = ask_claude(PROMPT.format(a=a, b=b))
    tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    cost = tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT

    emp, med = answer.get("employees"), answer.get("median_pay")
    emp_ok = verify(answer.get("employees_quote"), a, emp) if emp else False
    med_ok = verify(answer.get("median_quote"), b, med) if med else False
    pat_emp, pat_med = find_employees(a_text), find_median_pay(b_text)

    result = {
        "ticker": ticker, "name": row["title"], "model": MODEL,
        "employees": emp, "employees_verified": emp_ok, "employees_quote": answer.get("employees_quote"),
        "team_word": answer.get("team_word"),
        "median_pay": med, "median_verified": med_ok, "median_quote": answer.get("median_quote"),
        "pattern_employees": pat_emp[0] if pat_emp else None, "pattern_median": pat_med[0] if pat_med else None,
        "tokens_in": tin, "tokens_out": tout, "cost_usd": round(cost, 6),
        "stop_reason": usage.get("stop_reason"), "model_reply": usage.get("raw"),
        "excerpt_a_start": squash(a)[:1500], "excerpt_b_start": squash(b)[:800],
        "tenk_url": doc_url(cik, tenk) if tenk else None, "proxy_url": doc_url(cik, proxy) if proxy else None,
    }
    print(json.dumps(result, indent=2))
    print(f"\nCost of this company: ${cost:.5f}  ({tin:,} tokens in, {tout:,} out)."
          f"  At this rate 1,000 companies would cost about ${cost * 1000:.2f}.")
    os.makedirs(os.path.join(ROOT, "data", "ai-test"), exist_ok=True)
    with open(os.path.join(ROOT, "data", "ai-test", f"{ticker}.json"), "w") as f:
        json.dump(result, f, indent=2)


if __name__ == "__main__":
    for t in (sys.argv[1:] or ["TSCO"]):
        for one in re.split(r"[,\s]+", t):
            if one:
                main(one)
