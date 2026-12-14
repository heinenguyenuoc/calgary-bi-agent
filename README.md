# Calgary Community BI Agent (free-stack text-to-SQL)

Ask a question about Calgary's communities in plain English. The agent writes the SQL, checks it for safety, runs it on a
read-only DuckDB file and shows a table, a chart, a map (for community-level answers) and the SQL behind the answer.

```
Question ──► prompt = data dictionary (YAML) + few-shot ──► LLM ──► SQL
                                                                     │
   ┌── on error: feed it back to the LLM to fix (max 2 times) ◄── run on DuckDB (read-only, timeout) ◄── SQL guard (sqlglot)
   ▼
 Streamlit: table + chart + map + SQL + thumbs up/down      SQLite log ──► Admin console (log, tokens, drift, eval)
```

Same engine as the Energy BI Agent (`agent/`, `ui.py`, `app.py`, `eval/`); only the dataset folder `datasets/calgary/` is new.

## Data (all City of Calgary open data, extracts in `data/raw/`)

| Table | Grain | Rows | Period |
|---|---|---|---|
| `dim_community` | one per community / area | 337 | boundary file + names found in the crime file |
| `fact_crime_monthly` | community x month x category | 114,807 | 2012-01 to 2019-12 |
| `fact_population_yearly` | community x year | 1,771 | 2012 to 2019 (denominator for per-capita rates) |
| `fact_census` | one per residential community | 205 | one snapshot (probably 2019) |
| `fact_commute_2016` | one per community | 206 | 2016 |
| `fact_traffic_incident` | one per incident | 65,225 | 2016-12-06 to 2026-10-20 |
| `mart_community_safety` | one per census community, pre-joined | 205 | crime 2017-2019 + incidents (all years) + 2019 census population |

Things the data dictionary teaches the model (they are the usual ways a text-to-SQL agent gets this data wrong):
- "Crime" means `group_category = 'Crime'`; Disorder is ~77% of all counts.
- Pedestrian/cyclist safety, crime-vs-incident rates and correlations use `mart_community_safety` (the analysis table behind the team report: 181 residential communities with 1,000+ residents and crime data), with no joins.
- Crime ends in 2019. Questions about 2020+ crime, homicide, income etc. are refused.
- Traffic timestamps are UTC; the table has local-time columns (`hour_local`, `weekday_num`, `season`...) for rush-hour questions.
- Zero counts are not stored, so group-level rates start from the population table and LEFT JOIN the crime totals.
- Never join two fact tables row to row: aggregate each in a CTE, then join on `comm_code`.
- Census ratios have a few distorted rows (University of Calgary: 263 persons per dwelling): use `is_reliable`.

### What the build script changed (`datasets/calgary/build.py`)
- Used `crime_20122019_cleaned.csv`, not the raw "Community Crime and Disorder Statistics" export: the raw file has one corrupted row (Category = `1320.131`) and comma-formatted resident counts.
- 40 duplicate (community, month, category) rows were summed. Resident counts moved to `fact_population_yearly` so they cannot be summed by mistake.
- Crime names that are not in the boundary file were added to `dim_community`: 23 numbered sub-areas (`01E`, `10A`...) and one military site (`CFB-PMQ`).
- Shares were converted from 0-1 to 0-100 (`*_pct`) to match the commute table; the census `0` development era became NULL; the `sector_*` summary columns were dropped (recompute them with GROUP BY).
- Traffic: local time added; the per-row community ranks and ratios, `point`, `comm_id`, `modified_dt_utc` and the constant `incident_count` were dropped.
- `area_km2` and centroids come from the boundary polygons (equal-area projection).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY=...            # or GROQ_API_KEY ... see "Choosing a free LLM"
streamlit run app.py
```

`data/calgary.duckdb` (4.6 MB) is committed, so nothing needs building. To rebuild from the CSVs in `data/raw/`:
`pip install -r requirements-build.txt && python datasets/calgary/build.py`.

No API key? Set `LLM_PROVIDER=mock` to see the UI (it returns one fixed query, change it with `LLM_MOCK_SQL`).

### Choosing a free LLM
Gemini, Groq, OpenRouter (free tiers), Ollama (local) or Claude: see `agent/llm.py`. Default model names and free quotas change
often, so check the provider's page and override with `LLM_MODEL`. `LLM_FALLBACK_MODELS="a,b"` adds fallbacks for busy free models.

## Safety
1. **SQL guard** (sqlglot): one SELECT only, documented tables only, no file or table functions, a LIMIT is added.
2. **Read-only DuckDB** with external access disabled and a query timeout (so `CREATE`, `COPY`, `read_csv` fail even if the guard were bypassed).
3. Guests cannot choose the model; the Admin page needs `ADMIN_PASSWORD`; per-session and per-day limits protect the free quota.
4. Keys live only in environment variables or Streamlit Secrets, never in the repo.

## Tests and evaluation
```bash
python tests/test_offline.py              # no key needed: guard, read-only DB, and an "oracle LLM" through the whole pipeline
python eval/run_eval.py --gold-only       # the 37 reference SQLs all run
python tests/test_report_numbers.py      # the gold SQL reproduces the numbers published in the report and slides
python eval/run_eval.py                   # execution accuracy with the model in config.yaml (needs a key)
```
`datasets/calgary/questions.yaml`: 37 questions with reference SQL plus 2 out-of-scope questions the agent must refuse. 25 are general questions; 12 (`r01`-`r12`) come from the team report "Pedestrian and Cyclist Safety Within Calgary Communities" and the DATA 604 crime write-up.
The matching rule is the same as the Energy agent (column names and row order ignored, floats rounded to 2 decimals, extra columns allowed).
Reference answers for 9 of the 25 general questions (q07, q09, q14, q16, q17, q20, q22, q23, q25) were recomputed independently with pandas from the raw CSVs and matched. The 12 report questions reproduce the published figures: 181 communities, 2,366 pedestrian and 430 cyclist incidents, top-5 crime 2017-2019 (Beltline 4,987 = 5.17%), r = 0.81 / 0.74 / 0.64 / 0.61, 128 / 59 / 9 walk-vs-cycle communities, 77.4% disorder.
**No live-model accuracy has been measured yet**; `eval/results/` is empty until you run it.

## Deploy (Streamlit Community Cloud)
Push to GitHub (the repo is small), create the app with `app.py` as the entry point, and paste `.streamlit/secrets.toml.example`
(with real values) into the app's Secrets.

## Limits worth knowing
- The traffic extract has weeks with no records (21 Dec 2016 to 7 Feb 2017, late April 2019, mid-June to mid-September 2019, 29 May to 1 July 2025). Only 2018 and 2020-2024 are complete years.
- `mart_community_safety` mixes periods on purpose (as the report does): 2017-2019 crime, incidents from Dec 2016 to Oct 2026, a fixed 2019 census population. Residents are not exposure (downtown draws commuters and visitors), small areas give extreme rates (Pine Creek, Belvedere, Belmont), and cyclist incidents are almost absent before 2020 (15 in 2017-2019), probably a recording change. Results are associations, not causes.
- Crime data stops in 2019, traffic data goes to Oct 2026: the two overlap only in 2017-2019.
- The census file has no year column; commute data is from 2016. Treat cross-dataset comparisons as indicative.
- Community-level numbers are aggregates; nothing here is about individuals. Per-capita rates in small or non-residential areas are noisy (rankings require 1,000+ residents).
- No causal claims: a correlation between housing mix and commuting is not an explanation.

## Attribution
Data: City of Calgary Open Data (Open Government Licence - City of Calgary): community boundaries, civic census, 2016 commute modes, Community Crime and Disorder Statistics 2012-2019, traffic incidents.
