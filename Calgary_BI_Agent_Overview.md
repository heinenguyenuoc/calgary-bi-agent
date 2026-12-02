# Calgary Community BI Agent: a free-stack text-to-SQL assistant

Ask a question about Calgary's communities in plain English. The agent writes the SQL, checks it for safety, runs it on a read-only database, and shows a table, a chart, a map and the SQL behind the answer.

This is the second agent I built on the same engine as my Energy BI Agent. The engine (prompting, SQL guard, read-only database, self-repair, logging, admin console, evaluation) did not change; I swapped in a new dataset, a new data dictionary and a new set of evaluation questions. That is the point: the hard part of a BI agent is the data model and the semantic layer, not the plumbing.

- **Live demo:** [Streamlit link]
- **Source code:** [GitHub link]

## What it does

- Turns a question like *"Top 10 communities by violent crime per 1,000 residents in 2019"* into SQL, runs it, and shows the table, a chart and a map of the communities.
- Answers across four City of Calgary datasets: census, crime and disorder, commute modes and traffic incidents.
- Shows the generated SQL for every answer, so users can check how a number was produced.
- Lets users give a thumbs up or down on each answer.
- Has a password-protected admin console: query log, usage and token cost, schema drift check, and evaluation results.

## How it works

```
Question
  -> prompt = data dictionary (YAML) + few-shot examples
  -> LLM writes SQL
  -> SQL guard (sqlglot): one SELECT only, allowed tables only, no file or table functions
  -> DuckDB: read-only, no external access, timeout
  -> if it fails, the error goes back to the LLM to fix (max 2 attempts)
  -> Streamlit: table + chart + map + SQL + feedback buttons
  -> SQLite log -> admin console
```

| Part | Technology | Enterprise equivalent |
|---|---|---|
| Warehouse | DuckDB (single 4.6 MB file) | Amazon Redshift |
| LLM | Gemini free tier (Groq, OpenRouter, Ollama or Claude also supported) | Bedrock + Claude |
| Semantic layer | `data_dictionary.yaml` (tables, columns, units, metrics, rules, examples) | Dictionary in S3 / ontology |
| UI and admin | Streamlit | Web app + admin console |
| Hosting | Streamlit Community Cloud (free) | Cloud deployment |

## Data

- **Source:** City of Calgary Open Data, under the Open Government Licence - City of Calgary (attribution required).
- **Tables:** `dim_community` (337 communities and areas), `fact_crime_monthly` (114,807 rows, 2012-2019), `fact_population_yearly`, `fact_census` (205 communities, one snapshot), `fact_commute_2016` (206 communities), `fact_traffic_incident` (65,225 incidents, Dec 2016 to Oct 2026), and `mart_community_safety`, a pre-joined analysis table for pedestrian and cyclist safety.
- **Limits:** crime data stops in 2019, so questions about later crime, homicide, income or house prices are refused with a clear message. Crime and traffic data overlap only in 2017-2019.
- **Cleaning decisions** are documented in the repo README: which crime file was used and why, how duplicates were handled, what was converted or dropped.

## Safety and governance

- **Two layers of protection:** a SQL guard (sqlglot) before execution, and a read-only DuckDB connection with external access disabled and a query timeout. Even if the guard were bypassed, the database still refuses `CREATE`, `COPY` and `read_csv`.
- **Guests cannot choose the model.** Only an admin (password in Streamlit Secrets) sees the provider and model selector.
- **Usage limits** per session and per day protect the free API quota.
- **No secrets in the repo.** API keys and the admin password live only in Streamlit Secrets.
- The data is aggregated by community; it contains no individual-level records.

## Evaluation

- 37 questions with reference ("gold") SQL plus 2 out-of-scope questions the agent must refuse. 12 of them come from a team project on pedestrian and cyclist safety in Calgary communities, and the reference SQL reproduces the published figures (181 communities, 2,366 pedestrian and 430 cyclist incidents, correlations of 0.81 / 0.74 / 0.64 / 0.61, and so on).
- Metric: execution accuracy, meaning the agent's result must match the reference result (column names and row order ignored, floats rounded to 2 decimals, extra columns allowed). Results are reported per difficulty level.
- The reference SQL for all 37 questions runs successfully; 9 of the general reference answers were also recomputed independently in pandas from the raw files and matched.
- An offline test runs an "oracle" model (one that returns the reference SQL) through the whole pipeline: 39/39 pass. This checks the pipeline, guard and matching logic, not a real model.
- **Status:** I have not yet run the evaluation against a live model, so there is no accuracy number to report yet.

## Engineering details worth mentioning

- Traps in the data are handled in the semantic layer, not left to the model: "crime" excludes disorder (which is about 77% of all counts), traffic timestamps are UTC so the table carries local-time columns, zero counts are not stored so rates start from the population table, and a few distorted census rows are flagged with `is_reliable`.
- A pre-joined mart table answers the project's own analysis questions (rates per 1,000 residents, correlations, rankings) with no joins, which removes the most common source of wrong SQL: fan-out joins across fact tables with different periods.
- Per-capita rates use a separate population table, so resident counts cannot be summed by mistake. A rule tells the model never to join two fact tables row to row.
- Community-level answers include coordinates, and the UI draws them on a map.
- A standard-library-only LLM client (no SDK) with retries, timeouts, and fallback models when a free model is busy or slow.
- A self-repair loop: when SQL fails, the database error is sent back to the model to correct it.
- Schema drift check: compares the data dictionary with the real database schema.

## Lessons learned

- The hard part is not the AI. It is building trust: showing the SQL, collecting feedback, logging usage, and limiting what the tool can do.
- A clear semantic layer (units, rules, examples, and the known traps of each table) improves SQL quality more than prompt tweaks.
- Reusing the engine on a second dataset showed which parts are generic and which are not: the dictionary, the evaluation questions and a few chart rules (dates, small integer axes, coordinates) were the only things to change.

## Next steps

- Run the full evaluation on several free models and report accuracy per model and per difficulty.
- Add a review tab where an admin approves correct SQL, which is then added to the few-shot examples.
- Add more years of crime data if the City publishes a newer extract.

## Attribution

Data: City of Calgary Open Data (Open Government Licence - City of Calgary): community boundaries, civic census, 2016 commute modes, Community Crime and Disorder Statistics 2012-2019, traffic incidents.
