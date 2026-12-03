"""Pull employee counts and median employee pay out of SEC filing text.

These are plain functions with no network access, so they can be tested on
sample sentences (see test_extract.py).
"""
import html
import re

# Words companies use for their workforce.
TEAM_WORDS = (
    r"team members|associates|employees|colleagues|partners|people|workers|"
    r"crew members|AutoZoners|teammates|staff|personnel|persons|individuals"
)

NUM = r"(\d{1,3}(?:,\d{3})+|\d{4,7})"  # 52,000 or 52000
QUAL = r"(?:approximately|about|over|more than|roughly|nearly|around|some|a total of|almost|in excess of)?\s*"


def html_to_text(raw: str) -> str:
    """Strip tags and scripts from filing HTML, collapse whitespace."""
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    # inline-XBRL filings carry a large hidden data header; drop it and other hidden blocks
    raw = re.sub(r"(?is)<ix:header>.*?</ix:header>", " ", raw)
    raw = re.sub(r"(?is)<div[^>]*display:\s*none[^>]*>.*?</div>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    txt = html.unescape(raw).replace("\xa0", " ")
    txt = re.sub(r"[ \t\r\f\v]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return txt


def _to_int(s: str) -> int:
    return int(s.replace(",", ""))


def _norm_team(word: str) -> str:
    w = re.sub(r"\s+", " ", word.strip())
    low = w.lower()
    if low in ("people", "personnel", "staff", "workers", "persons", "individuals"):
        return "employees"
    common = ("team members", "associates", "employees", "colleagues", "partners",
              "crew members", "teammates")
    return low if low in common else w   # keep brand words like "AutoZoners"


EXCLUDE_CTX = re.compile(
    r"represented by|covering|contracts? (?:covering|expir)|bargaining unit|labor union|unions?\b|collective bargaining|termination|terminat|laid off|layoff|"
    r"reduction|went out|strike|severance|restructur|plan involved|eliminat|holders of record|"
    r"shareholders|stockholders|customers|members of our board|volunteer|trained|hired|hire |"
    r"participat|enrolled|eligible|received|completed|attended|promoted|veterans|interns|"
    r"subsidiar(y|ies) of|acquired|joined us|percent|%", re.I)
EMPLOY_CTX = re.compile(r"employ|workforce|we had|we have|had approximately|have approximately|"
                        r"as of|human capital|our people|headcount|total of|team of|with over|with more than|with approximately", re.I)


def _sentence(reg, mm):
    a = max(reg.rfind(". ", 0, mm.start()), reg.rfind("\n", 0, mm.start()), reg.rfind("; ", 0, mm.start())) + 1
    b = len(reg)
    for sep in (". ", "\n", "; "):
        k = reg.find(sep, mm.end())
        if k != -1:
            b = min(b, k)
    return reg[a:b]


def find_employees(text: str):
    """Return (count, team_word, snippet) or None.

    Collects every "N employees/associates/team members" statement in the
    Human Capital part of a 10-K (or the whole document if there is none),
    drops ones about unions, layoffs, training and so on, and returns the
    largest remaining figure, which is the total workforce. Handles
    "26,000 full-time and 26,000 part-time" splits and "2.1 million associates".
    """
    # every place the filing talks about its workforce (the first hit is often the table of contents)
    starts = [m.start() for m in re.finditer(r"(?i)human capital|our people\b|our workforce|\bemployees\s*\n|\bteam members\s*\n|\bassociates\s*\n", text)]
    region = "\n".join(text[a: a + 6000] for a in starts[:12]) if starts else text

    split = re.compile(
        QUAL + NUM + r"\s+full[- ]time\s*(?:" + TEAM_WORDS + r")?\s*(?:and|,)\s*" + QUAL + NUM
        + r"\s+part[- ]time\s+(" + TEAM_WORDS + r")", re.I)
    plain = re.compile(QUAL + NUM + r"\s+(?:full[- ]time and part[- ]time\s+|full- and part-time\s+|"
                       r"total\s+|global\s+|U\.S\.\s+|worldwide\s+|dedicated\s+)?(" + TEAM_WORDS + r")\b", re.I)
    after = re.compile(r"(?:total |global |worldwide )?workforce (?:of|was|totaled|consisted of|included) " + QUAL + NUM, re.I)
    million = re.compile(QUAL + r"(\d{1,2}(?:\.\d{1,2})?)\s+million\s+(" + TEAM_WORDS + r")\b", re.I)

    cands = []
    for mm in split.finditer(region):
        total = _to_int(mm.group(1)) + _to_int(mm.group(2))
        sent = _sentence(region, mm)
        if 500 <= total <= 3_000_000 and not EXCLUDE_CTX.search(sent):
            cands.append((total, _norm_team(mm.group(3)), mm))
    for mm in after.finditer(region):
        n = _to_int(mm.group(1))
        if 500 <= n <= 3_000_000 and not EXCLUDE_CTX.search(_sentence(region, mm)):
            cands.append((n, "employees", mm))
    for mm in million.finditer(region):
        n = int(round(float(mm.group(1)) * 1_000_000))
        sent = _sentence(region, mm)
        if n <= 3_000_000 and EMPLOY_CTX.search(sent) and not EXCLUDE_CTX.search(sent):
            cands.append((n, _norm_team(mm.group(2)), mm))
    for mm in plain.finditer(region):
        n = _to_int(mm.group(1))
        sent = _sentence(region, mm)
        if 500 <= n <= 3_000_000 and EMPLOY_CTX.search(sent) and not EXCLUDE_CTX.search(sent):
            cands.append((n, _norm_team(mm.group(2)), mm))
    if not cands:
        return None
    n, word, mm = max(cands, key=lambda c: c[0])
    return n, word, _snip(region, mm)


MEDIAN = re.compile(
    r"median(?:[- ]paid|[- ]compensated)?\s+(?:full-time\s+|part-time\s+|hourly\s+)?"
    r"(employee|associate|team member|worker|colleague|partner|teammate|AutoZoner|crew member|member of our workforce)s?"
    r"(?:\u2019s|'s)?"
    r"([^$]{0,420}?)\$\s?(\d{1,3}(?:,\d{3})+|\d{5,6})(?:\.\d{2})?", re.I)


def find_median_pay(text: str):
    """Return (dollars, snippet) for the median employee's annual total
    compensation (CEO pay ratio disclosure), or None.

    Requires "median employee/associate/team member ... $N" with no other
    dollar figure in between, so tables of peer-group medians and director
    pay are skipped.
    """
    for m in MEDIAN.finditer(text):
        between = m.group(2).lower()
        if re.search(r"peer|director|equity|stock unit|target|salary range|market", between):
            continue
        # a CEO mention is fine when it is excluded ("other than our CEO"), not when the amount is the CEO's
        if re.search(r"ceo|chief executive", between) and not re.search(r"other than|excluding|exclusive of|except", between):
            continue
        v = _to_int(m.group(3))
        if 12_000 <= v <= 500_000:
            return v, re.sub(r"\s+", " ", m.group(0))[:300]
    return None


def _snip(reg, mm):
    return re.sub(r"\s+", " ", reg[max(0, mm.start() - 80): mm.end() + 40]).strip()


def debug_snippets(text, pattern, n=3, width=500):
    """Short excerpts around a keyword, saved when extraction fails so the
    extractors can be improved from real filing wording."""
    out = []
    for m in re.finditer(pattern, text, re.I):
        sn = re.sub(r"\s+", " ", text[max(0, m.start() - 100): m.start() + width]).strip()
        if re.search(r"\d", sn):
            out.append(sn)
        if len(out) >= n:
            break
    return out
