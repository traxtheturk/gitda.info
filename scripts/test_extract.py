"""Run: python3 scripts/test_extract.py  — checks the extractors on real filing wording."""
from extract import find_employees, find_median_pay, html_to_text

EMP = [
    ("Human Capital\nTractor Supply's approximately 26,000 full-time and 26,000 part-time Team Members are", 52000, "team members"),
    ("Human Capital Resources\nAs of February 28, 2025, we employed approximately 194,200 full-time and part-time employees, including divisional and regional managers", 194200, "employees"),
    ("Human Capital\nAt the end of fiscal 2025, we employed over 470,000 associates.", 470000, "associates"),
    ("Human Capital\nAs of the end of fiscal 2025, we had approximately 300,000 associates.", 300000, "associates"),
    ("Human Capital\nAs of August 30, 2025, we employed approximately 341,000 employees worldwide.", 341000, "employees"),
    ("Item 1. Business\nWe operate approximately 2,600 stores in 49 states.\nHuman Capital\nAs of August 2025, we employed approximately 130,000 AutoZoners.", 130000, "AutoZoners"),
    ("Human Capital\nWe had approximately 9,800 holders of record. We had approximately 93,000 Team Members.", 93000, "team members"),
    ("Human Capital\nAs of year end we employed approximately 415,000 team members in our stores and distribution centers.", 415000, "team members"),
    ("Human Capital\nWe have approximately 1,200,000 customers. Our workforce totaled about 60,000 employees.", 60000, "employees"),
]
MED = [
    ("The median Team Member's annual total compensation for fiscal 2025 that would be reportable in the Summary Compensation Table was $24,376. As a result, the fiscal 2025 CEO pay ratio is 1,324:1.", 24376),
    ("The Annual Total Compensation for 2025 for our median-paid associate, excluding Mr. Ellison, was $37,371.", 37371),
    ("the Fiscal 2025 total annual compensation for our CEO was $21,830,088 . We estimate that the Fiscal 2025 total annual compensation for the median Team Member was $27,506 . The median Team Member is employed part-time.", 27506),
    ("the fiscal 2026 annual total compensation of our CEO was $29,240,930, the fiscal 2026 annual total compensation of our median associate was $30,520, and the ratio of these amounts was 958:1.", 30520),
]
ok = True
for txt, n, word in EMP:
    r = find_employees(txt)
    good = r and r[0] == n and r[1] == word
    ok &= bool(good); print("EMP", "PASS" if good else f"FAIL got {r}", n)
for txt, v in MED:
    r = find_median_pay(txt)
    good = r and r[0] == v
    ok &= bool(good); print("MED", "PASS" if good else f"FAIL got {r}", v)
assert html_to_text("<p>a&nbsp;b</p><script>x</script>").strip() == "a b"
print("ALL PASS" if ok else "SOME FAILED"); raise SystemExit(0 if ok else 1)
