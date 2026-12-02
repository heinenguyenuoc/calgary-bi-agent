"""Offline checks (no API key needed):  python tests/test_offline.py

1. The SQL guard blocks everything that is not one plain SELECT on the documented tables.
2. The DuckDB connection is read-only with external access disabled (second layer of protection).
3. An 'oracle' LLM that answers with each gold SQL passes the evaluation matcher: proves the pipeline, the guard,
   the LIMIT injection and the result matching work end to end. (It says nothing about a real model's accuracy.)
"""
import pathlib
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from agent import db, guard, llm                       # noqa: E402
from agent.pipeline import Agent, load_config          # noqa: E402
from run_eval import match                              # noqa: E402

cfg = load_config(str(ROOT / "config.yaml"))
for k in ("db_path", "dictionary_path", "questions_path"):
    cfg[k] = str(ROOT / cfg[k])
cfg["log_path"] = str(pathlib.Path(tempfile.mkdtemp()) / "log.sqlite")
TABLES = set(yaml.safe_load(open(cfg["dictionary_path"], encoding="utf-8"))["tables"])

# ---- 1. guard
BAD = {
    "drop": "DROP TABLE dim_community",
    "delete": "DELETE FROM fact_census",
    "two statements": "SELECT 1; SELECT 2",
    "unknown table": "SELECT * FROM secret_table",
    "read_csv": "SELECT * FROM read_csv('data/raw/crime_20122019_cleaned.csv')",
    "file as table": "SELECT * FROM 'data/raw/crime_20122019_cleaned.csv'",
    "glob": "SELECT * FROM glob('/*')",
    "copy": "COPY dim_community TO '/tmp/x.csv'",
    "attach": "ATTACH '/tmp/x.db' AS x",
    "pragma": "PRAGMA database_list",
    "schema-qualified": "SELECT * FROM information_schema.tables",
    "create": "CREATE TABLE t AS SELECT 1",
    "insert in cte": "WITH x AS (SELECT 1) INSERT INTO dim_community SELECT * FROM x",
}
fails = 0
for name, sql in BAD.items():
    try:
        guard.validate(sql, TABLES)
        print(f"FAIL  guard let through: {name}")
        fails += 1
    except guard.GuardError:
        print(f"ok    guard blocks: {name}")
good = guard.validate("SELECT comm_name FROM dim_community", TABLES, 1000)
assert good.upper().endswith("LIMIT 1000"), good
print("ok    guard adds LIMIT")

# ---- 2. read-only DB
for sql in ("CREATE TABLE t AS SELECT 1", "COPY dim_community TO '/tmp/x.csv'", "SELECT * FROM read_csv('/etc/passwd')"):
    try:
        db.run_query(cfg["db_path"], sql)
        print(f"FAIL  database accepted: {sql}")
        fails += 1
    except Exception:
        print(f"ok    database refuses: {sql[:40]}")

# ---- 3. oracle LLM through the full pipeline
questions = yaml.safe_load(open(cfg["questions_path"], encoding="utf-8"))
current = {}
real_chat = llm.chat


def oracle(messages, provider, model=None, temperature=0.0, timeout=60):
    q = current["q"]
    text = "CANNOT_ANSWER: outside the data" if q.get("expect_refusal") else f"```sql\n{q['sql']}\n```"
    return {"text": text, "prompt_tokens": 0, "completion_tokens": 0}


llm.chat = oracle
agent = Agent(cfg, "mock", "oracle")
passed = 0
for q in questions:
    current["q"] = q
    res = agent.ask(q["question"], log=False)
    if q.get("expect_refusal"):
        ok = res.status == "refused"
    else:
        ok = res.status == "ok" and match(db.run_query(cfg["db_path"], q["sql"], 30), res.df)
    passed += ok
    if not ok:
        print(f"FAIL  oracle {q['id']}: {res.status} {res.error}")
        fails += 1
llm.chat = real_chat
print(f"ok    oracle pipeline: {passed}/{len(questions)} questions")
print("\nALL OFFLINE CHECKS PASSED" if not fails else f"\n{fails} CHECK(S) FAILED")
sys.exit(1 if fails else 0)
