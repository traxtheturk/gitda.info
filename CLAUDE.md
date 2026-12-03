# gitda.info

A one-page site (GitHub Pages, custom domain via `CNAME`) that shows workers at large public companies what raise their company's profits could support, and gives them a letter to share with coworkers.

## Files
- `index.html` — the whole site: markup, styles and script in one file. Loads `companies.json`; falls back to a small built-in list if that file is missing.
- `companies.json` — generated. Do not hand-edit; change `data/overrides.json` or the scripts instead.
- `scripts/build_companies.py` — pulls net income (SEC XBRL frames), employee counts (latest 10-K) and median employee pay (latest proxy) for the largest profitable U.S. filers. Needs internet access to sec.gov.
- `scripts/extract.py` — text extractors; `scripts/test_extract.py` tests them on real filing wording (`python3 scripts/test_extract.py`).
- `data/overrides.json` — hand corrections keyed by ticker (name, emp, med, team, extra, contact, committee, unionized, exclude).
- `data/cache.json` — filing cache so monthly runs only download new filings.
- `data/review.json` — companies left out because something wasn't found; check these by hand and add overrides.
- `.github/workflows/update-data.yml` — runs the pipeline monthly, on manual dispatch, and when scripts or overrides change; commits the results.

## The formula (keep site text and code in sync)
- Hours = employees × 1,500
- Full raise/hr = (net income × 2/3) ÷ (hours × 1.08 × 0.76)
- Ceiling = median annual pay ÷ 1,500; base raise = min(full raise, ceiling); the rest is a bonus
- Company keeps net income ÷ 3

## Rules
- Only the Tractor Supply letter is signed with a real committee and contact; other letters are templates with fill-in blanks. Never put the organizer's contact on another company's letter.
- Every number on the site must link to its source filing.
- Changes to `main` go live in about a minute.
