"""Sidebar filters and short follow-up memory, turned into text for the LLM."""

MEMORY_TURNS = 2          # how many earlier answered questions a follow-up can refer to


def filter_text(years: tuple[int, int] | None, sectors: list[str], communities: list[str], categories: list[str]) -> str:
    """Empty string when nothing is selected."""
    parts = []
    if years:
        span = f"years {years[0]} to {years[1]}" if years[0] != years[1] else f"year {years[0]}"
        parts.append(span + " (filter the year column of the fact tables; mart_community_safety has fixed periods, "
                     "so do not use it with a year filter)")
    if sectors:
        parts.append("sectors (dim_community.sector): " + ", ".join(sectors))
    if communities:
        parts.append("communities (dim_community.comm_name): " + ", ".join(communities))
    if categories:
        parts.append("crime categories (fact_crime_monthly.category): " + ", ".join(categories))
    return "; ".join(parts)


def previous_turns(history: list) -> list[tuple[str, str]]:
    """(question, sql) of the latest answered questions, oldest first. history holds (question, Result)."""
    return [(q, r.sql) for q, r in history if r.status == "ok"][-MEMORY_TURNS:]
