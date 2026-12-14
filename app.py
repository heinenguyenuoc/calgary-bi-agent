"""Streamlit UI: Ask page (chat) + Admin console (query log, usage, schema drift, eval results).

Run locally:  streamlit run app.py
Deploy:       see README ("Deploy"). Put API keys and ADMIN_PASSWORD in the platform Secrets, never in the repo.
"""
import hmac
import html
import importlib.util
import json
import os
import pathlib

import pandas as pd
import streamlit as st

import ui
from agent import llm
from agent import db
from agent.context import filter_text, previous_turns
from agent.drift import check, load_dictionary
from agent.filters import describe
from agent.pipeline import Agent, load_config

cfg = load_config()
UI = cfg["ui"]
st.set_page_config(page_title=UI["app_name"], page_icon=UI["icon"], layout="wide")
ui.inject_css()

# Streamlit Cloud secrets -> environment variables (so llm.py can read the keys). Ignored if there are no secrets.
try:
    for _k in st.secrets:
        if isinstance(st.secrets[_k], str):
            os.environ.setdefault(_k, st.secrets[_k])
except Exception:
    pass

MAX_PER_SESSION = int(cfg.get("max_questions_per_session", 15))
MAX_PER_DAY = int(cfg.get("max_queries_per_day", 200))

def ensure_data() -> None:
    """If the database is missing (e.g. first deploy), build it with the dataset's build script (a few seconds)."""
    if pathlib.Path(cfg["db_path"]).exists():
        return
    spec = importlib.util.spec_from_file_location("dataset_build", cfg["build_script"])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(cfg["db_path"], cfg["raw_dir"])      # needs the raw CSVs in raw_dir and: pip install shapely pyproj


@st.cache_resource
def get_agent(provider: str, model: str) -> Agent:
    ensure_data()
    return Agent(cfg, provider, model)


def admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "")


def is_admin() -> bool:
    return bool(st.session_state.get("is_admin"))


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    ui.brand_sidebar(UI["sidebar_sub"], UI["app_name"])
    pages = ["Ask", "Admin"]
    page = st.radio("Page", pages, label_visibility="collapsed")
    st.divider()
    default_provider = cfg["llm"]["provider"]
    provider = default_provider
    model = cfg["llm"]["model"] or llm.default_model(default_provider)
    if is_admin():   # only admin can change provider/model, so guests cannot spend your key on expensive models
        providers = list(llm.PROVIDERS)
        provider = st.selectbox("LLM provider", providers, index=providers.index(default_provider))
        model = st.text_input("Model", value=cfg["llm"]["model"] if provider == default_provider
                              else llm.default_model(provider), key=f"model_{provider}",
                              help="Model names change over time: check the provider's model list.")
    filter_panel = st.container()
    filter_box = st.empty()       # filled after the latest answer is known
    st.caption(UI["source_note"])

# ---------------------------------------------------------------- start agent
boot = st.empty()      # fixed slot, so the page layout does not shift between the first run and later runs
if "booted" not in st.session_state:
    with boot.container():
        with st.status("Starting the agent (loading data and data dictionary)...", expanded=False) as status:
            try:
                agent = get_agent(provider, model)
                status.update(label="Agent ready", state="complete")
                st.session_state["booted"] = True
            except Exception as e:
                status.update(label="Startup failed", state="error")
                st.error(f"Could not start the agent: {e}")
                st.stop()
    boot.empty()
else:
    try:
        agent = get_agent(provider, model)
    except Exception as e:
        st.error(f"Could not start the agent: {e}")
        st.stop()


def show_result(res, key: str) -> None:
    if res.status == "refused":
        st.info(f"This question is outside what the data can answer: {res.error}")
        return
    if res.status != "ok":
        st.error(res.error or "Unknown error")
        if res.sql and is_admin():
            st.code(res.sql, language="sql")
        return
    if res.used_context:
        st.caption("Previous question was sent as context (used only if this one is a follow-up).")
    read = describe(res.sql)
    st.info("**How I read your question:** " + (" · ".join(read) or "no filters, all rows")
            + ". If that is not what you meant, ask again with the year or community spelled out.", icon="🔎")
    st.caption(f"{len(res.df):,} rows · {res.latency_ms / 1000:.1f}s · {res.attempts} attempt(s) · "
               f"{res.prompt_tokens + res.completion_tokens:,} tokens")
    df = res.df
    chart = ui.pastel_chart(df)
    pts = ui.map_points(df)
    if df.shape == (1, 1) and pd.api.types.is_number(df.iloc[0, 0]):        # a single number gets a big figure
        st.metric(str(df.columns[0]).replace("_", " "), ui.fmt_num(df.iloc[0, 0]) if df.iloc[0, 0] % 1 else f"{df.iloc[0, 0]:,.0f}")
    names = (["Chart"] if chart is not None else []) + (["Map"] if pts is not None else []) + ["Table", "SQL"]
    tabs = dict(zip(names, st.tabs(names)))
    if chart is not None:
        with tabs["Chart"]:
            st.altair_chart(chart, width="stretch")
    if pts is not None:
        with tabs["Map"]:
            st.map(pts, size=250, zoom=10, color="#DB2777")
    with tabs["Table"]:
        st.dataframe(ui.style_df(df), width='stretch', hide_index=True)
    with tabs["SQL"]:
        st.code(res.sql, language="sql")
        for bad_sql, err in res.history:
            st.caption(f"Failed attempt: {err}")
            st.code(bad_sql, language="sql")
    c1, c2, _ = st.columns([1, 1, 8])
    if c1.button("👍", key=f"up_{key}"):
        agent.log.set_feedback(res.log_id, 1)
        st.toast("Feedback saved: correct")
    if c2.button("👎", key=f"down_{key}"):
        agent.log.set_feedback(res.log_id, -1)
        st.toast("Feedback saved: incorrect")


@st.cache_data
def filter_choices() -> tuple[list[str], list[str], list[str]]:
    con = db.connect(cfg["db_path"])
    try:
        def col(sql: str) -> list[str]:
            return [r[0] for r in con.execute(sql).fetchall()]
        return (col("SELECT DISTINCT sector FROM dim_community WHERE sector IS NOT NULL ORDER BY 1"),
                col("SELECT comm_name FROM dim_community WHERE community_class = 'Residential' ORDER BY 1"),
                col("SELECT DISTINCT category FROM fact_crime_monthly ORDER BY group_category, category"))
    finally:
        con.close()


@st.cache_data
def headline_numbers() -> list[tuple[str, str]]:
    con = db.connect(cfg["db_path"])
    try:
        def one(sql: str) -> int:
            return con.execute(sql).fetchone()[0]
        communities = one("SELECT COUNT(*) FROM fact_census")
        residents = one("SELECT SUM(residents) FROM fact_census")
        crimes = one("SELECT SUM(crime_count) FROM fact_crime_monthly WHERE group_category = 'Crime' AND year = 2019")
        incidents = one("SELECT COUNT(*) FROM fact_traffic_incident")
        return [(f"{communities:,}", "residential communities with census data"),
                (f"{residents:,}", "residents in the census snapshot"),
                (f"{crimes:,}", "crimes reported in 2019 (latest year)"),
                (f"{incidents:,}", "traffic incidents, Dec 2016 to Oct 2026")]
    finally:
        con.close()


YEAR_MIN, YEAR_MAX = 2012, 2026        # crime starts in 2012; traffic incidents end in 2026


def clear_all() -> None:
    st.session_state["history"] = []
    for key in ("f_from", "f_to", "f_sectors", "f_communities", "f_categories"):
        st.session_state.pop(key, None)


filters, remember = "", True
if page == "Ask":
    sector_names, community_names, category_names = filter_choices()
    with filter_panel:
        st.markdown("**Filters for your next question**")
        left, right = st.columns(2)
        year_from = left.number_input(f"From (min {YEAR_MIN})", min_value=YEAR_MIN, max_value=YEAR_MAX, value=YEAR_MIN, step=1, key="f_from")
        year_to = right.number_input(f"To (max {YEAR_MAX})", min_value=YEAR_MIN, max_value=YEAR_MAX, value=YEAR_MAX, step=1, key="f_to")
        years = (int(min(year_from, year_to)), int(max(year_from, year_to)))     # typed backwards still works
        st.caption("Crime: 2012-2019 · Traffic: Dec 2016 to Oct 2026")
        sectors = st.multiselect("Sectors", sector_names, key="f_sectors", placeholder="All")
        communities = st.multiselect("Communities", community_names, key="f_communities", placeholder="All")
        categories = st.multiselect("Crime types", category_names, key="f_categories", placeholder="All")
        remember = st.checkbox("Remember previous question (for follow-ups)", value=True, key="f_remember")
        st.button("Clear filters and answers", on_click=clear_all, width="stretch", key="clear_all")
    filters = filter_text(None if years == (YEAR_MIN, YEAR_MAX) else years, sectors, communities, categories)

# ---------------------------------------------------------------- Ask
if page == "Ask":
    st.session_state.setdefault("history", [])
    ui.header("City of Calgary open data", "Ask about Calgary's communities",
              "Plain English in, SQL-backed answers out: chart, map, table and the query behind it.", headline_numbers())
    st.caption(f"{UI['coverage_note']} · English questions work best. Percentages are on a 0-100 scale.")
    clicked = None
    typed = st.chat_input(UI["chat_placeholder"])      # pinned to the bottom of the page wherever it is called
    box = st.expander("Example questions") if st.session_state["history"] or typed else st.container()
    with box:
        for col, (title, questions) in zip(st.columns(len(UI["sample_groups"])), UI["sample_groups"].items()):
            col.markdown(f'<div class="group-title">{title}</div>', unsafe_allow_html=True)
            for sample in questions:
                if col.button(sample, width="stretch", key=f"sample_{sample}"):
                    clicked = sample
    question = typed or clicked

    def show_question(q: str) -> None:
        st.markdown(f'<div class="question">{html.escape(q)}</div>', unsafe_allow_html=True)

    def show_answer(res, key: str) -> None:
        with st.chat_message("assistant", avatar=UI["icon"]):
            show_result(res, key)

    for i, (q, res) in enumerate(st.session_state["history"]):      # oldest first, like a chat
        show_question(q)
        show_answer(res, str(i))

    if question:                                                    # the new question goes underneath
        asked = st.session_state.get("asked", 0)
        if not is_admin() and asked >= MAX_PER_SESSION:
            st.warning(f"This demo allows {MAX_PER_SESSION} questions per session. Reload the page to start a new session.")
        elif not is_admin() and agent.log.count_today() >= MAX_PER_DAY:
            st.warning("The demo has reached today's question limit (to stay within the free API quota). Please come back tomorrow.")
        else:
            show_question(question)
            loader = st.empty()
            ui.show_loader(loader)
            context = previous_turns(st.session_state["history"]) if remember else []
            result = agent.ask(question, context=context, filters=filters)
            result.used_context, result.used_filters = bool(context), filters
            loader.empty()
            st.session_state["history"].append((question, result))
            st.session_state["asked"] = asked + 1
            show_answer(result, str(len(st.session_state["history"]) - 1))
    if st.session_state["history"]:
        last = st.session_state["history"][-1][1]
        with filter_box.container():
            st.markdown("**Filters in the latest answer**")
            if last.status == "ok":
                st.code("\n".join(describe(last.sql)) or "No filters: all rows", language=None, wrap_lines=True)
            else:
                st.caption("No query was run for the latest question.")

# ---------------------------------------------------------------- Admin
else:
    st.header("Admin console")
    if not is_admin():
        if not admin_password():
            st.info("The Admin page is locked. Set the `ADMIN_PASSWORD` environment variable (or Secret) and restart the app.")
            st.stop()
        pw = st.text_input("Password", type="password")
        if pw and hmac.compare_digest(pw.encode(), admin_password().encode()):
            st.session_state["is_admin"] = True
            st.rerun()
        elif pw:
            st.error("Wrong password.")
        st.stop()

    t1, t2, t3, t4 = st.tabs(["Query log", "Usage & cost", "Schema drift", "Eval results"])
    with t1:
        st.dataframe(agent.log.recent(200), width='stretch', hide_index=True)
    with t2:
        stats = agent.log.stats()
        st.dataframe(ui.style_df(stats), width='stretch', hide_index=True)
        if stats.empty:
            st.info("No queries yet.")
        st.caption(f"Today (UTC): {agent.log.count_today()}/{MAX_PER_DAY} questions. Token columns show usage; "
                   "on a free tier the cost is zero but the quota still needs watching.")
    with t3:
        if st.button("Run drift check"):
            rep = check(load_dictionary(cfg["dictionary_path"]), cfg["db_path"])
            (st.success if rep["ok"] else st.warning)(
                "Data dictionary matches the database schema." if rep["ok"] else "The data dictionary and the database differ:")
            st.json({k: v for k, v in rep.items() if k != "ok"})
    with t4:
        files = sorted(pathlib.Path("eval/results").glob("*.json"))
        if not files:
            st.info("No results yet. Run: python eval/run_eval.py")
        for f in files:
            r = json.loads(f.read_text(encoding="utf-8"))
            st.metric(f"{r['provider']} / {r['model']}", f"{r['accuracy_pct']}%", f"{r['correct']}/{r['n']} correct")
            if r.get("by_difficulty"):
                st.caption(" · ".join(f"{k}: {v['correct']}/{v['n']}" for k, v in r["by_difficulty"].items()))
            with st.expander("Details"):
                st.dataframe(pd.DataFrame(r["details"]), width='stretch', hide_index=True)
