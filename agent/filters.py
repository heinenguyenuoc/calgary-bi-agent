"""Describe in plain words which conditions a query applied, read from its SQL (not from the LLM)."""
import sqlglot
from sqlglot import exp


def _text(node: exp.Expression) -> str:
    node = node.copy()
    for col in node.find_all(exp.Column):
        col.set("table", None)                      # drop aliases such as e. or c.
    if isinstance(node, exp.Column) and node.name == "in_analysis":
        return "Only residential communities with 1,000+ residents and crime data"
    if isinstance(node, exp.Column) and node.name == "is_reliable":
        return "Only communities with reliable census figures"
    if isinstance(node, exp.Not) and isinstance(node.this, exp.Is) and isinstance(node.this.expression, exp.Null):
        return f"{node.this.this.sql(dialect='duckdb')} has a value"
    return node.sql(dialect="duckdb")


def _split(node: exp.Expression):
    if isinstance(node, exp.And):
        yield from _split(node.this)
        yield from _split(node.expression)
    else:
        yield node


def describe(sql: str, max_rows: int = 1000) -> list[str]:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return []
    out = []
    if any(t.name == "mart_community_safety" for t in tree.find_all(exp.Table)):
        out.append("Safety summary table: crime 2017-2019, incidents Dec 2016 to Oct 2026, census population")
    for where in tree.find_all(exp.Where):
        out += [_text(c) for c in _split(where.this)]
    for join in tree.find_all(exp.Join):            # a year or value can also be fixed in the ON clause
        on = join.args.get("on")
        if on is not None:
            out += [_text(c) for c in _split(on) if c.find(exp.Literal)]
    order = tree.args.get("order")
    if order is not None:
        for o in order.expressions:
            key = o.this
            if isinstance(key, exp.Literal) and not key.is_string and 0 < int(key.name) <= len(tree.selects):
                name = tree.selects[int(key.name) - 1].alias_or_name        # ORDER BY 2 -> the column's name
            else:
                name = _text(key)
            out.append(f"Sorted by {name}, {'high to low' if o.args.get('desc') else 'low to high'}")
    limit = tree.args.get("limit")
    if limit is not None and limit.expression.sql() != str(max_rows):   # the guard's own safety cap is not news
        out.append(f"Show at most {limit.expression.sql()} rows")
    return list(dict.fromkeys(out))
