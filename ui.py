"""UI helpers: the Calgary theme (sunset gradient, coral to purple), number formatting and charts."""
import html
import re

import altair as alt
import pandas as pd
import streamlit as st

PASTEL = ["#EC4899", "#F97316", "#8B5CF6", "#F59E0B", "#6D28D9", "#FB7185", "#A855F7", "#9A8C98"]
INK = "#17292B"
FONT_URL = "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=Space+Grotesk:wght@500;700&display=swap"

CSS = """
<style>
@import url('__FONT_URL__');

.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button, .stApp a,
.stApp [data-testid="stMarkdownContainer"], .stApp [data-testid="stCaptionContainer"], .stApp [data-baseweb="select"] div {
  font-family: 'IBM Plex Sans', sans-serif !important;
}
.stApp h1, .stApp h2, .stApp h3, .stApp .head-title, .stApp .brand-name, .stApp .kpi-value, .stApp .group-title {
  font-family: 'Space Grotesk', sans-serif !important;
}
.stApp { background: #F6F3EC; color: __INK__; }
[data-testid="stHeader"] { background: transparent; }

/* dark sidebar */
[data-testid="stSidebar"] { background: #0E3235; }
[data-testid="stSidebar"] p, [data-testid="stSidebar"] label, [data-testid="stSidebar"] [data-testid="stCaptionContainer"] { color: #D5E5E3 !important; }
[data-testid="stSidebar"] input, [data-testid="stSidebar"] [data-baseweb="select"] div { color: __INK__ !important; }
[data-testid="stSidebar"] [data-baseweb="select"] > div, [data-testid="stSidebar"] [data-baseweb="input"],
[data-testid="stSidebar"] [data-testid="stNumberInputContainer"] { background: #FFFFFF; border-radius: 4px; }
[data-testid="stSidebar"] [data-testid="stCode"] pre { background: #154448; }
[data-testid="stSidebar"] [data-testid="stCode"] code { color: #F3F7F6 !important; }
[data-testid="stSidebar"] button[kind="secondary"] p { color: __INK__ !important; }
.brand { border-left: 6px solid #DB2777; padding-left: .7rem; margin: .4rem 0 1rem; }
.brand-name { font-size: 1.5rem; font-weight: 700; line-height: 1.15; color: #FFFFFF; }
.brand-sub { color: #9FC0BD; font-size: .85rem; text-transform: uppercase; letter-spacing: .08em; }

/* header and number tiles */
.head-kicker { color: #B4531C; font-weight: 600; font-size: .85rem; letter-spacing: .14em; text-transform: uppercase; }
.head-title { font-size: 2.5rem; font-weight: 700; line-height: 1.15; margin: .15rem 0 .3rem; color: __INK__; }
.head-sub { color: #56696B; margin-bottom: 1rem; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: .7rem; margin-bottom: 1.2rem; }
.kpi { background: #FFFFFF; border: 1px solid #E2DCCF; border-top: 4px solid #0F6B6E; border-radius: 4px; padding: .7rem .9rem; }
.kpi-value { font-size: 1.7rem; font-weight: 700; color: #0E3235; }
.kpi-label { font-size: .85rem; color: #6A7A7B; }
.group-title { font-weight: 700; color: #0E3235; border-bottom: 2px solid #DB2777; padding-bottom: .25rem; margin-bottom: .5rem; }

/* square cards and buttons */
.stApp [data-testid="stBaseButton-secondary"] { border-radius: 4px; border: 1px solid #DDD6C8; background: #FFFFFF; color: __INK__;
  height: auto; min-height: 2.6rem; padding: .55rem .9rem; justify-content: flex-start; }
.stApp [data-testid="stBaseButton-secondary"] p { white-space: normal; text-align: left; }
.stApp [data-testid="stBaseButton-secondary"]:hover { border-color: #0F6B6E; color: #0F6B6E; background: #F0F7F6; }
[data-testid="stChatMessage"] { background: #FFFFFF; border: 1px solid #E2DCCF; border-radius: 4px; padding: 1rem 1.2rem; }
[data-testid="stChatInput"] { border-radius: 4px; }
[data-testid="stAlertContainer"] { background: #EEF5F4; border-radius: 4px; border-left: 4px solid #0F6B6E; }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] strong { color: #0E3235 !important; }
.question { font-family: 'Space Grotesk', sans-serif; font-size: 1.15rem; font-weight: 700; background: #0E3235; color: #FFFFFF;
            border-radius: 4px; padding: .7rem 1rem; margin: 1rem 0 .2rem; border-left: 6px solid #DB2777; }

/* loader: a moving bar */
.load { height: 6px; border-radius: 3px; background: linear-gradient(90deg, #E2DCCF 0 30%, #DB2777 50%, #E2DCCF 70%);
        background-size: 200% 100%; animation: slide 1.2s linear infinite; margin: .8rem 0 .3rem; }
@keyframes slide { from { background-position: 200% 0; } to { background-position: -200% 0; } }
.load-text { color: #56696B; font-size: .9rem; }

[data-testid="stSidebar"] { background: linear-gradient(180deg,#4A1D5F 0%,#7A2552 60%,#A8432F 100%) !important; }
.banner { background: linear-gradient(110deg,#F97316,#EC4899 55%,#8B5CF6); border-radius: 18px; padding: 1.4rem 1.6rem 1.1rem; margin-bottom: .9rem; }
.banner .head-kicker, .banner .head-title, .banner .head-sub { color: #FFFFFF !important; }
.banner .head-sub { margin-bottom: 0; opacity: .92; }
.brand { border-left-color: #FDBA74; }
.kpi { border-radius: 14px; border-top: 0; box-shadow: 0 6px 18px rgba(30,30,80,.08); }
.kpi-value { background: linear-gradient(110deg,#F97316,#EC4899 55%,#8B5CF6); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
.group-title { border-bottom: 3px solid transparent; border-image: linear-gradient(110deg,#F97316,#EC4899 55%,#8B5CF6) 1; }
.stApp [data-testid="stBaseButton-secondary"] { border-radius: 12px; }
.stApp [data-testid="stBaseButton-secondary"]:hover { border-color: #FDBA74; color: #FDBA74; }
.stApp { background: #FFF8F6; }
.question { background: linear-gradient(110deg,#7A2552,#5B21B6); border-left-color: #F97316; }
[data-testid="stAlertContainer"] { background: #FDF0F6; border-left-color: #EC4899; }

</style>
"""


def inject_css() -> None:
    st.markdown(CSS.replace("__FONT_URL__", FONT_URL).replace("__INK__", INK), unsafe_allow_html=True)


def brand_sidebar(sub: str = "text-to-SQL", name: str = "BI Agent") -> None:
    st.markdown(f'<div class="brand"><div class="brand-name">{html.escape(name)}</div>'
                f'<div class="brand-sub">{html.escape(sub)}</div></div>', unsafe_allow_html=True)


def header(kicker: str, title: str, sub: str, tiles: list[tuple[str, str]]) -> None:
    cards = "".join(f'<div class="kpi"><div class="kpi-value">{html.escape(v)}</div><div class="kpi-label">{html.escape(l)}</div></div>'
                    for v, l in tiles)
    st.markdown(f'<div class="banner"><div class="head-kicker">{html.escape(kicker)}</div><div class="head-title">{html.escape(title)}</div>'
                f'<div class="head-sub">{html.escape(sub)}</div></div><div class="kpis">{cards}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------ numbers
def fmt_num(v) -> str:
    """Thousands separators with a sensible number of decimals (9,082,359 / 1,234.5 / 12.34 / 0.231)."""
    if v is None or pd.isna(v):
        return "–"
    a = abs(v)
    if a >= 1000:
        return f"{v:,.0f}"
    if a >= 10:
        return f"{v:,.1f}"
    if a >= 1:
        return f"{v:,.2f}"
    return f"{v:.3f}"


_ID_LIKE = re.compile(r"year|yr|(^|_)id$|^id$|code|licen[cs]e", re.I)


def style_df(df: pd.DataFrame):
    """pandas Styler: commas in numbers, plain dates; years and ids are left alone (2025, not 2,025)."""
    fmts = {}
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_bool_dtype(s):
            continue
        if str(c) in ("centroid_lat", "centroid_lon", "latitude", "longitude"):
            fmts[c] = lambda v: "–" if pd.isna(v) else f"{v:.4f}"
        elif pd.api.types.is_datetime64_any_dtype(s):
            fmts[c] = lambda v: "–" if pd.isna(v) else f"{v:%Y-%m-%d}"
        elif pd.api.types.is_integer_dtype(s):
            if _ID_LIKE.search(str(c)) or (len(s) and s.between(1900, 2100).all()):
                continue
            fmts[c] = lambda v: f"{v:,.0f}"
        elif pd.api.types.is_float_dtype(s):
            fmts[c] = fmt_num
    return df.style.format(fmts, na_rep="–")


# ------------------------------------------------------------------ charts
def _unit(col: str) -> str:
    c = col.lower()
    if c.endswith("_pct") or "share" in c or "percent" in c:
        return "percent"
    return "rate" if "per_" in c else "number"


def pastel_chart(df: pd.DataFrame):
    """Pastel Altair chart: area for time series, bars otherwise (horizontal when labels are long). None = not chartable."""
    df = df.drop(columns=[c for c in ("centroid_lat", "centroid_lon", "latitude", "longitude") if c in df.columns])   # map columns, not metrics
    if df.shape[1] < 2 or not (2 <= len(df) <= 200):
        return None
    # long format (category, year, value) -> pivot to one column per category so each country becomes one line
    pivoted = False
    if df.shape[1] == 3 and pd.api.types.is_numeric_dtype(df.iloc[:, 0]) and not pd.api.types.is_numeric_dtype(df.iloc[:, 1]) \
            and not pd.api.types.is_datetime64_any_dtype(df.iloc[:, 0]) and df.iloc[:, 0].between(1900, 2100).all():
        df = df.iloc[:, [1, 0, 2]]          # (year, category, value) -> (category, year, value)
    if df.shape[1] == 3 and not pd.api.types.is_numeric_dtype(df.iloc[:, 0]) and pd.api.types.is_numeric_dtype(df.iloc[:, 2]) \
            and ((pd.api.types.is_integer_dtype(df.iloc[:, 1]) and df.iloc[:, 1].between(1900, 2100).all())
                 or pd.api.types.is_datetime64_any_dtype(df.iloc[:, 1])):
        c, y, v = df.columns
        df = df.pivot_table(index=y, columns=c, values=v, aggfunc="first").reset_index()
        df.columns = [str(x) for x in df.columns]
        pivoted = True                      # every column is the same measure, so keep them all
    xcol = df.columns[0]
    ycols = [c for c in df.columns[1:] if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
    if not ycols:
        return None
    if not pivoted:                         # one unit per axis: never counts, rates and percentages together
        ycols = [c for c in ycols if _unit(str(c)) == _unit(str(ycols[0]))]
        lead = float(df[ycols[0]].abs().max() or 0)
        ycols = [c for c in ycols if lead == 0 or 0.05 <= float(df[c].abs().max() or 0) / lead <= 20]
    ycols = ycols[:8]
    is_time = pd.api.types.is_datetime64_any_dtype(df[xcol])
    small_int = pd.api.types.is_integer_dtype(df[xcol]) and df[xcol].between(0, 31).all()   # hour of day, month number, weekday...
    if not is_time and pd.api.types.is_numeric_dtype(df[xcol]) and not df[xcol].between(1900, 2100).all() and not small_int:
        return None   # numeric x that is not a year or a small category code: a bar chart would be meaningless
    year_axis = (not is_time and pd.api.types.is_integer_dtype(df[xcol]) and len(df) >= 6
                 and df[xcol].between(1900, 2100).all())   # integer years -> time series
    if year_axis:
        is_time, xs = True, pd.to_datetime(df[xcol].astype(str), format="%Y")
    else:
        xs = df[xcol].astype("string") if not is_time else df[xcol]
    long = pd.concat([pd.DataFrame({"x": xs, "metric": str(c), "value": df[c].astype(float)}) for c in ycols],
                     ignore_index=True)
    multi = len(ycols) > 1
    color = alt.Color("metric:N", scale=alt.Scale(range=PASTEL), legend=alt.Legend(title=None, orient="bottom", columns=4, labelLimit=240) if multi else None)
    value_axis = alt.Axis(format=",.2~f", title=None, grid=True, gridColor="#E9E4D8", domain=False, ticks=False,
                          labelColor="#6A7A7B", labelFontSize=12)
    tip = [alt.Tooltip("x:T" if is_time else "x:N", title=str(xcol), format="%Y" if year_axis else ""), alt.Tooltip("metric:N", title="series"),
           alt.Tooltip("value:Q", title="value", format=",.2f")]
    base = alt.Chart(long)
    if is_time:
        if multi:       # overlapping areas hide each other: draw lines
            mark = base.mark_line(strokeWidth=3, point={"filled": True, "size": 40}, interpolate="monotone")
        else:
            mark = base.mark_area(line={"strokeWidth": 3}, point={"filled": True, "size": 60}, opacity=0.45,
                                  interpolate="monotone")
        chart = mark.encode(
            x=alt.X("x:T", title=None, axis=alt.Axis(labelColor="#6A7A7B", grid=False, domain=False, ticks=False,
                                                     **({"format": "%Y", "tickCount": "year"} if year_axis else {}))),
            y=alt.Y("value:Q", axis=value_axis, stack=None), color=color, tooltip=tip)
    else:
        horizontal = len(df) <= 15 and xs.str.len().max() > 12
        cat_axis = alt.Axis(title=None, labelColor=INK, labelLimit=260, labelFontSize=12, ticks=False, domain=False,
                            labelAngle=0 if (horizontal or xs.str.len().max() <= 8) else -30)
        if horizontal:
            enc = dict(y=alt.Y("x:N", sort=None, axis=cat_axis), x=alt.X("value:Q", axis=value_axis), color=color, tooltip=tip)
            if multi:
                enc["yOffset"] = alt.YOffset("metric:N")
            chart = base.mark_bar(cornerRadiusTopRight=2, cornerRadiusBottomRight=2).encode(**enc)
        else:
            enc = dict(x=alt.X("x:N", sort=None, axis=cat_axis), y=alt.Y("value:Q", axis=value_axis), color=color, tooltip=tip)
            if multi:
                enc["xOffset"] = alt.XOffset("metric:N")
            chart = base.mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(**enc)
    height = 42 * len(df) + 40 if (not is_time and len(df) <= 15 and xs.str.len().max() > 12) else 340
    return (chart.properties(height=max(height, 200), background="transparent").configure_view(strokeWidth=0)
            .configure(font="IBM Plex Sans").configure_legend(labelColor=INK, labelFontSize=12))


# ------------------------------------------------------------------ map
def map_points(df: pd.DataFrame):
    """Return a lat/lon frame when the result has coordinates (latitude/longitude or centroid_lat/centroid_lon), else None."""
    for la, lo in (("centroid_lat", "centroid_lon"), ("latitude", "longitude")):
        if la in df.columns and lo in df.columns:
            pts = df[[la, lo]].rename(columns={la: "lat", lo: "lon"}).dropna()
            pts = pts[pts["lat"].between(50.5, 51.5) & pts["lon"].between(-114.6, -113.5)]
            return pts if 0 < len(pts) <= 2000 else None
    return None


# ------------------------------------------------------------------ loader
def show_loader(placeholder, text: str = "Querying Calgary data…") -> None:
    placeholder.markdown(f'<div class="load"></div><div class="load-text">{html.escape(text)}</div>', unsafe_allow_html=True)
