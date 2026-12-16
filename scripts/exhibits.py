"""Find where a figure appears in a filing: the printed page number, the section,
and the exact line or sentence, so the site can show (and link to) the passage.

No network access here; build_companies.py passes in the filing HTML.
Test: python3 scripts/test_exhibits.py <folder of sample filings>
"""
import html as htmlmod
import re
from urllib.parse import quote as urlquote

from extract import html_to_text

EXH_VER = 1  # bump to re-read every filing's passages

BREAK = re.compile(r"page-break-(?:before|after)\s*:\s*always|break-(?:before|after)\s*:\s*page", re.I)
IX_TAG = re.compile(r"<ix:nonFraction\b([^>]*)>", re.I)
ATTR = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"')
PAGE_TOKEN = re.compile(r"^(?:page\s+)?((?:[A-Z]{1,2}-)?\d{1,3})\.?$", re.I)

# statement titles, matched with spaces removed (filings sometimes split words: "INC OME STATEMENTS")
INCOME_HEAD = re.compile(r"(?:CONSOLIDATED)?(?:STATEMENTS?OF(?:CONSOLIDATED)?(?:COMPREHENSIVE)?(?:INCOME|OPERATIONS|EARNINGS)"
                         r"(?:AND(?:OTHER)?COMPREHENSIVE(?:INCOME|LOSS|EARNINGS)(?:\(LOSS\))?)?|INCOMESTATEMENTS?)")
CASH_HEAD = re.compile(r"(?:CONSOLIDATED)?(?:STATEMENTS?OF(?:CONSOLIDATED)?CASHFLOWS?|CASHFLOWS?STATEMENTS?)")
HEAD_WORDS = ("CONSOLIDATED", "STATEMENTS", "STATEMENT", "OF", "COMPREHENSIVE", "INCOME", "OPERATIONS", "EARNINGS",
              "AND", "OTHER", "LOSS", "CASH", "FLOWS", "FLOW", "(LOSS)")
EMP_HEAD = re.compile(r"^(?:Item\s+1\.?\s+)?(?:Our\s+)?(?:Human\s+Capital(?:\s+Resources|\s+Management)?|Employees|People|Team\s+Members|Associates|Workforce|Colleagues)"
                      r"(?:\s+(?:and|&)\s+(?:Culture|Human\s+Capital|Talent))?:?$", re.I)
PAY_HEAD = re.compile(r"^(?:CEO\s+)?Pay\s+Ratio\b.{0,40}$|^.{0,50}\bPay\s+Ratio(?:\s+Disclosure)?$", re.I)


def norm(t):
    t = t.replace("\u200b", "").replace("\ufeff", "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", t).strip()


class Filing:
    """A filing split into its printed pages."""

    def __init__(self, raw):
        self.raw = raw
        cuts = [0]
        for m in BREAK.finditer(raw):
            p = raw.rfind("<", 0, m.start())
            if p > cuts[-1]:
                cuts.append(p)
        cuts.append(len(raw))
        self.cuts = cuts
        self._text = {}
        self._cands = {}

    def n(self):
        return len(self.cuts) - 1

    def page_of(self, pos):
        lo, hi = 0, self.n() - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.cuts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def text(self, i):
        if i not in self._text:
            self._text[i] = html_to_text(self.raw[self.cuts[i]:self.cuts[i + 1]]) if 0 <= i < self.n() else ""
        return self._text[i]

    def _candidates(self, i):
        """Page-number-looking tokens at the top or bottom of page i."""
        if i in self._cands:
            return self._cands[i]
        lines = [norm(l) for l in self.text(i).split("\n") if norm(l)]
        out = []
        for l in lines[:4] + lines[-4:]:
            for piece in l.split("|"):
                m = PAGE_TOKEN.match(piece.strip())
                if m:
                    out.append(m.group(1))
        # "McDonald's Corporation 2025 Annual Report 39" / "39 2025 Proxy Statement"
        if lines and len(lines[-1]) < 90:
            m = re.search(r"[A-Za-z]\s+((?:[A-Z]{1,2}-)?\d{1,3})$", lines[-1])
            if m:
                out.append(m.group(1))
        if lines and len(lines[0]) < 90:
            m = re.match(r"^((?:[A-Z]{1,2}-)?\d{1,3})\s+[A-Za-z]", lines[0])
            if m:
                out.append(m.group(1))
        self._cands[i] = out
        return out

    @staticmethod
    def _split(tok):
        m = re.match(r"^((?:[A-Z]{1,2}-)?)(\d+)$", tok, re.I)
        return (m.group(1).upper(), int(m.group(2))) if m else None

    def printed(self, i):
        """The page's printed number, only if a neighbouring page continues the count."""
        for tok in self._candidates(i):
            a = self._split(tok)
            if not a:
                continue
            for j, step in ((i - 1, -1), (i + 1, 1), (i - 2, -2), (i + 2, 2)):
                for t2 in self._candidates(j) if 0 <= j < self.n() else []:
                    b = self._split(t2)
                    if b and b[0] == a[0] and b[1] == a[1] + step:
                        return tok
        return None


def _attrs(s):
    return {k.lower(): v for k, v in ATTR.findall(s)}


def _row(raw, pos):
    a = raw.rfind("<tr", 0, pos)
    b = raw.find("</tr>", pos)
    if a < 0 or b < 0 or b - a > 20000:
        return ""
    return norm(htmlmod.unescape(re.sub(r"<[^>]+>", " ", raw[a:b])).replace("\xa0", " "))


def _head(text, rx):
    """A statement title near the top of the page, written out with spaces."""
    sq = re.sub(r"\s", "", norm(text[:900])).upper()
    m = rx.search(sq)
    if not m:
        return None
    s, words = m.group(0), []
    while s:
        w = next((w for w in HEAD_WORDS if s.startswith(w)), None)
        if not w:
            break
        words.append(w)
        s = s[len(w):]
    return " ".join(words) if words else None


def _unit(text):
    m = re.search(r"in\s+(thousands|millions|billions)", text, re.I)
    return m.group(1).lower() if m else None


def _title(s):
    small = {"of", "and", "in", "the"}
    return " ".join(w.lower() if w.lower() in small and k else w.capitalize() for k, w in enumerate(s.split()))


def find_fact(f, concepts, value, head_rx, url):
    """Locate the tagged figure `value` (dollars) for any of `concepts` in the statement whose heading matches head_rx."""
    raw, best = f.raw, None
    for m in IX_TAG.finditer(raw):
        a = _attrs(m.group(1))
        name = a.get("name", "").split(":")[-1]
        if name not in concepts:
            continue
        end = raw.find("</ix:nonFraction>", m.end())
        if end < 0:
            continue
        shown = norm(htmlmod.unescape(re.sub(r"<[^>]+>", "", raw[m.end():end])).replace("\xa0", " "))
        try:
            v = float(shown.replace(",", "")) * 10 ** int(a.get("scale", "0") or 0)
        except ValueError:
            continue
        if not value or abs(abs(v) - abs(value)) > max(0.005 * abs(value), 1):
            continue
        i = f.page_of(m.start())
        head = _head(f.text(i), head_rx)
        score = (2 if head and "COMPREHENSIVE" not in head.upper() else 1 if head else 0)
        if best is None or score > best[0]:
            best = (score, m, a, shown, i, head)
        if score == 2:
            break
    if not best:
        return None
    _, m, a, shown, i, head = best
    row = _row(raw, m.start())
    label = re.split(r"\s[\$\(\d—-]", row, maxsplit=1)[0].strip() if row else ""
    # a highlighting link works only if the first time the number appears is on this page
    full_first = next((k for k in range(f.n()) if shown in f.text(k)), None)
    link = url + ("#:~:text=" + urlquote(shown, safe="").replace("-", "%2D") if full_first == i
                  else ("#" + a["id"] if a.get("id") else ""))
    return {"page": f.printed(i), "sec": _title(head) if head else None, "label": label, "row": row[:240],
            "num": shown, "unit": _unit(f.text(i)), "link": link}


def find_quote(f, quote, head_rx, url):
    """Locate a sentence; give its page, the nearest section heading above it, and a highlighting link."""
    if not quote:
        return None
    q = norm(quote)
    key = q[:80]
    sq = re.sub(r"\s", "", key)  # filings sometimes split a word across tags ("approxima tely")
    for i in range(f.n()):
        if sq in re.sub(r"\s", "", norm(f.text(i))):
            sec = None
            for j in (i, i - 1, i - 2):  # heading on this page above the quote, or the pages before
                if j < 0:
                    break
                lines = [l.strip() for l in f.text(j).split("\n")]
                if j == i:
                    cut = next((k for k, l in enumerate(lines) if sq[:40] in re.sub(r"\s", "", norm(l))), None)
                    lines = lines[:cut] if cut else lines
                hits = [l for l in lines if l and len(l) <= 60 and head_rx.match(l)]
                if hits:
                    sec = norm(hits[-1])
                    break
            return {"page": f.printed(i), "sec": sec, "quote": quote, "link": frag_link(url, quote)}
    return {"page": None, "sec": None, "quote": quote, "link": frag_link(url, quote)}


def frag_link(url, q):
    w = norm(q).split(" ")
    enc = lambda t: urlquote(t, safe="").replace("-", "%2D")
    if len(w) <= 9:
        return url + "#:~:text=" + enc(" ".join(w))
    return url + "#:~:text=" + enc(" ".join(w[:5])) + "," + enc(" ".join(w[-4:]))


def tenk_exhibits(raw, url, ni=None, div=None, buy=None, emp_quote=None):
    f = Filing(raw)
    out = {}
    if ni:
        out["ni"] = find_fact(f, (ni["concept"],), ni["val"], INCOME_HEAD, url)
    if div:
        out["div"] = find_fact(f, (div["concept"],), div["val"], CASH_HEAD, url)
    if buy:
        out["buy"] = find_fact(f, (buy["concept"],), buy["val"], CASH_HEAD, url)
    if emp_quote:
        out["emp"] = find_quote(f, emp_quote, EMP_HEAD, url)
    return {k: v for k, v in out.items() if v}


def proxy_exhibits(raw, url, med_quote):
    if not med_quote:
        return {}
    r = find_quote(Filing(raw), med_quote, PAY_HEAD, url)
    return {"med": r} if r else {}
