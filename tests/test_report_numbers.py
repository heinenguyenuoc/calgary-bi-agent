"""The gold SQL for the team-report questions (r01-r12) must reproduce the numbers published in the slides / DATA 604 write-up.
Run:  python tests/test_report_numbers.py
"""
import pathlib
import sys

import duckdb
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
con = duckdb.connect(str(ROOT / "data" / "calgary.duckdb"), read_only=True)
Q = {q["id"]: q for q in yaml.safe_load(open(ROOT / "datasets/calgary/questions.yaml", encoding="utf-8"))}


def rows(qid):
    return con.execute(Q[qid]["sql"]).fetchall()


checks = []


def check(name, got, want, tol=0.0):
    ok = abs(got - want) <= tol if isinstance(want, (int, float)) else got == want
    checks.append(ok)
    print(("ok    " if ok else "FAIL  ") + f"{name}: got {got!r}, report says {want!r}")


r = rows("r01")
check("r01 top5 names", [x[0] for x in r], ["BELTLINE", "DOWNTOWN COMMERCIAL CORE", "FOREST LAWN", "BOWNESS", "MARLBOROUGH"])
check("r01 top5 counts", [int(x[1]) for x in r], [4987, 3473, 1441, 1226, 1150])
check("r01 Beltline share %", float(r[0][2]), 5.17, 0.005)
check("r02 communities / ped / cyc / with cyclist", [int(v) for v in rows("r02")[0]], [181, 2366, 430, 130])
r = rows("r03")
check("r03 names", [x[0] for x in r], ["DOWNTOWN COMMERCIAL CORE", "SUNALTA", "SOUTHVIEW", "DOWNTOWN EAST VILLAGE", "FOREST LAWN"])
check("r03 DNC rate", float(r[0][1]), 20.96, 0.005)
check("r04 DNC crime / ped", [float(v) for v in rows("r04")[0][:2]], [399.98, 20.96])
r = rows("r05")[0]
for name, got, want in zip(("crime_ped", "ped_cyc", "crime_cyc", "crime_active"), r, (0.81, 0.74, 0.64, 0.61)):
    check(f"r05 {name}", float(got), want, 0.005)
check("r06 walk / cycle / tie", [int(v) for v in rows("r06")[0]], [128, 59, 9])
check("r07 in both top-10 lists include", {"MEADOWLARK PARK", "DOWNTOWN COMMERCIAL CORE"} <= {x[0] for x in rows("r07")}, True)
r = rows("r08")
check("r08 outlier", (r[0][0], int(r[0][2])), ("PINE CREEK", 14))
check("r09 top2 apartments", {x[0] for x in rows("r09")[:5]} >= {"BELTLINE", "DOWNTOWN COMMERCIAL CORE"}, True)
check("r10 disorder %", float(rows("r10")[0][0]), 77.4, 0.05)
check("r11 rows with 1-2 events %", float(rows("r11")[0][0]), 63.7, 0.05)
check("r12 cyclist 2017-2019", int(rows("r12")[0][0]), 15)
print("\nALL REPORT NUMBERS REPRODUCED" if all(checks) else "\nSOME NUMBERS DIFFER")
sys.exit(0 if all(checks) else 1)
