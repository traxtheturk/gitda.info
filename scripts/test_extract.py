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
EMP += [
    ("Human Capital\nAs of December 31, 2025, we employed approximately 141,000 people. Contracts set to expire in 2026 include the following: A contract covering approximately 9,000 employees across 36 states.", 141000, "employees"),
    ("Human Capital\nAs of December 31, 2025, Boeing had approximately 172,000 employees. During 2025, employees represented by IAM District 837, which represents approximately 3,200 employees at our St. Louis area sites, went out on strike.", 172000, "employees"),
    ("Human Capital\nAs of December 31, 2025, we had 3,100 employees. In 2023 the plan involved the termination of approximately 1,072 employees.", 3100, "employees"),
    ("Our People\nAs of January 30, 2026, Lowe's employed approximately 167,000 full-time associates and 109,000 part-time associates, primarily in the United States", 276000, "associates"),
    ("Human Capital\nWe employ approximately 2.1 million associates worldwide, with approximately 1.6 million in the U.S.", 2100000, "associates"),
]
EMP += [
    ("Human Capital\nAs of December 31, 2025, we employed approximately 140,990 persons.", 140990, "employees"),
    ("Human Capital\nAs of December 31, 2025, our total workforce was approximately 172,000.", 172000, "employees"),
    ("Human Capital\nAs of December 27, 2025, we employed approxima tely 26,000 full-time and 26,000 part-time team members and use contractors", 52000, "team members"),
]
MED = [
    ("The median Team Member's annual total compensation for fiscal 2025 that would be reportable in the Summary Compensation Table was $24,376. As a result, the fiscal 2025 CEO pay ratio is 1,324:1.", 24376),
    ("The Annual Total Compensation for 2025 for our median-paid associate, excluding Mr. Ellison, was $37,371.", 37371),
    ("the Fiscal 2025 total annual compensation for our CEO was $21,830,088 . We estimate that the Fiscal 2025 total annual compensation for the median Team Member was $27,506 . The median Team Member is employed part-time.", 27506),
    ("The annual total compensation for our Interim CEO was $14,400,108. The annual total compensation of our median associate for 2025 was $34,552. As a result", 34552),
    ("The annual total compensation of our median-paid associate, other than our CEO, was $37,881 . Our median-paid associate for Fiscal 2025 was an hourly employee", 37881),
    ("The fiscal 2025 annual total compensation of the median compensated employee (a full-time store associate) of our temporary, part-time and full-time employee base who were employed as of the last day of our 2025 fiscal year was $18,951.", 18951),
    ("The 2025 annual total compensation of our median compensated employee (identified from all full- and part-time permanent and temporary employees worldwide, excluding our CEO) was $40,206; Mr. Jassy's 2025 annual total compensation", 40206),
    ("Our median employee\u2019s total compensation for Fiscal 2026 was $282,050. Our CEO\u2019s Fiscal 2026 total compensation", 282050),
    ("the fiscal 2026 annual total compensation of our CEO was $29,240,930, the fiscal 2026 annual total compensation of our median associate was $30,520, and the ratio of these amounts was 958:1.", 30520),
]
NOT_MED = [
    "positioned near the median of the Company's Peer Group and recommended an increase of $15,000 to the annual deferred stock unit equity award",
    "Median $58,269 $35,673 177,600 $70,986 $90,116",
]
ok = True
for txt in NOT_MED:
    r = find_median_pay(txt)
    ok &= r is None; print("NOT_MED", "PASS" if r is None else f"FAIL got {r}")
for txt, n, word in EMP:
    r = find_employees(txt)
    good = r and r[0] == n and r[1] == word
    ok &= bool(good); print("EMP", "PASS" if good else f"FAIL got {r}", n)
for txt, v in MED:
    r = find_median_pay(txt)
    good = r and r[0] == v
    ok &= bool(good); print("MED", "PASS" if good else f"FAIL got {r}", v)
assert html_to_text("<p>a&nbsp;b</p><script>x</script>").strip() == "a b"
assert "Member" not in html_to_text('<div style="display:none"><ix:header>us-gaap:EmployeeStockOptionMember</ix:header></div><p>ok</p>')
print("ALL PASS" if ok else "SOME FAILED"); raise SystemExit(0 if ok else 1)
