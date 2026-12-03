"""Pull employee counts and median employee pay out of SEC filing text.

These are plain functions with no network access, so they can be tested on
sample sentences (see test_extract.py).
"""
import html
import re

# Words companies use for their workforce.
TEAM_WORDS = (
    r"team members|associates|employees|colleagues|partners|people|workers|"
    r"crew members|AutoZoners|teammates|staff|personnel"
)

NUM = r"(\d{1,3}(?:,\d{3})+|\d{4,7})"  # 52,000 or 52000
QUAL = r"(?:approximately|about|over|more than|roughly|nearly|around|some|a total of|almost|in excess of)?\s*"


def html_to_text(raw: str) -> str:
    """Strip tags and scripts from filing HTML, collapse whitespace."""
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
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
    if low in ("people", "personnel", "staff", "workers"):
        return "employees"
    common = ("team members", "associates", "employees", "colleagues", "partners",
              "crew members", "teammates")
    return low if low in common else w   # keep brand words like "AutoZoners"


def find_employees(text: str):
    """Return (count, team_word, snippet) or None.

    Looks first inside the Human Capital / Employees part of a 10-K, then
    the whole document. Handles "26,000 full-time and 26,000 part-time"
    splits by adding them together.
    """
    regions = []
    m = re.search(r"(?i)human capital", text)
    if m:
        regions.append(text[m.start(): m.start() + 12000])
    m = re.search(r"(?im)^\s*employees\s*$", text)
    if m:
        regions.append(text[m.start(): m.start() + 6000])
    regions.append(text)

    split = re.compile(
        QUAL + NUM + r"\s+full[- ]time\s*(?:" + TEAM_WORDS + r")?\s*(?:and|,)\s*" + QUAL + NUM
        + r"\s+part[- ]time\s+(" + TEAM_WORDS + r")", re.I)
    plain = re.compile(QUAL + NUM + r"\s+(?:full[- ]time and part[- ]time\s+|full- and part-time\s+|"
                       r"total\s+|global\s+|U\.S\.\s+|worldwide\s+|dedicated\s+)?(" + TEAM_WORDS + r")\b", re.I)
    for reg in regions:
        for mm in split.finditer(reg):
            ft, pt, word = _to_int(mm.group(1)), _to_int(mm.group(2)), mm.group(3)
            total = ft + pt
            if 500 <= total <= 3_000_000:
                return total, _norm_team(word), _snip(reg, mm)
        for mm in plain.finditer(reg):
            n = _to_int(mm.group(1))
            ctx = reg[max(0, mm.start() - 160): mm.end() + 40].lower()
            # the sentence the number sits in
            sent_start = max(reg.rfind(". ", 0, mm.start()), reg.rfind("\n", 0, mm.start())) + 1
            sent = reg[sent_start: mm.end()].lower()
            # must be about employing people, not stores, customers or shares
            if not re.search(r"employ|workforce|team|associate|headcount|we had|we have|human capital", ctx):
                continue
            if re.search(r"shareholders|stockholders|holders of record|customers|members of our board", sent):
                continue
            if 500 <= n <= 3_000_000:
                return n, _norm_team(mm.group(2)), _snip(reg, mm)
    return None


def find_median_pay(text: str):
    """Return (dollars, snippet) for the median employee's annual total
    compensation from a proxy statement's CEO pay ratio section, or None."""
    for m in re.finditer(r"(?i)median", text):
        win = text[m.start(): m.start() + 450]
        around = text[max(0, m.start() - 250): m.start() + 450]
        if not re.search(r"(?i)compensat|pay|paid|earn", around):
            continue
        # skip the CEO's number: look for the first dollar figure in a plausible employee range
        for d in re.finditer(r"\$\s?(\d{1,3}(?:,\d{3})+|\d{4,6})(?:\.\d{2})?(?!\s*(?:million|billion))", win):
            v = _to_int(d.group(1))
            pre = win[max(0, d.start() - 120): d.start()].lower()
            if "ceo" in pre[-60:] or "chief executive" in pre[-80:]:
                continue
            if 12_000 <= v <= 400_000:
                return v, re.sub(r"\s+", " ", win[: d.end() - 0 + 40]).strip()[:300]
    return None


def _snip(reg, mm):
    return re.sub(r"\s+", " ", reg[max(0, mm.start() - 80): mm.end() + 40]).strip()
