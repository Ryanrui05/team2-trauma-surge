"""When does the South Side's trauma surge hit?  Streamlit dashboard on Snowflake TRAUMA.SERVING.

Run:  streamlit run app/app.py        (credentials: see app/README.md; never in this file)
Every chart reads a view in TRAUMA.SERVING (warehouse/09_serving_views.sql), which reads the Gold
star schema. The views are small (at most ~13k rows), so each is read once and cached (10 min).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sf  # noqa: E402  (local module, path set just above)

# ---------------------------------------------------------------------------------------------
# Constants and styling
# ---------------------------------------------------------------------------------------------
UCM_LAT, UCM_LON = 41.7886, -87.6045            # UChicago Medicine, 5841 S Maryland Ave
AREAS_GEOJSON = "https://data.cityofchicago.org/resource/igwz-8jzy.geojson"
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

# Databricks gold counts the warehouse must match (databricks/03_eda_queries_recon.py, check 3).
EXPECTED = {"fact_rows": 7_988_981, "violent_total": 970_056,
            "crash_total": 160_303, "corridor_hours": 81_252}

INK, INK_2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQ = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]   # one hue
DIV = [[0.0, "#1757ac"], [0.25, "#84b9f3"], [0.5, "#efefef"], [0.75, "#f29a9a"],
       [1.0, "#c62f30"]]                                         # diverging blue-gray-red
# Color follows the corridor, never its rank (fixed categorical order).
CORRIDOR_COLORS = {"Lake Shore Dr": "#257de0", "Stony Island": "#f47230", "Garfield": "#00b894",
                   "Dr Martin L King Jr": "#f2a600", "55th": "#ee7fac"}
PAIR = ["#257de0", "#f47230"]

MEASURES = {"All trauma (violent + injury crashes)": "total",
            "Violent crime": "violent",
            "Injury crashes": "crash"}

st.set_page_config(page_title="Trauma surge · UChicago Medicine", page_icon="🚑", layout="wide")


def style(fig: go.Figure, height: int = 380) -> go.Figure:
    fig.update_layout(template="plotly_white", height=height, margin=dict(l=8, r=8, t=36, b=8),
                      font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif",
                                color=INK, size=13),
                      legend=dict(orientation="h", y=1.08, x=0, title_text=""),
                      hoverlabel=dict(bgcolor="white", font_color=INK), barcornerradius=4)
    fig.update_xaxes(gridcolor=GRID, linecolor=AXIS, tickfont_color=INK_2, title_font_color=INK_2)
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS, tickfont_color=INK_2, title_font_color=INK_2)
    return fig


def how_label(h: int) -> str:
    """Hour of week (0 = Sunday 00:00) -> 'Sat 11 PM'."""
    h = int(h) % 168
    hr = h % 24
    return f"{DAYS[h // 24]} {hr % 12 or 12} {'AM' if hr < 12 else 'PM'}"


def hour_label(hr: int) -> str:
    return f"{hr % 12 or 12} {'AM' if hr < 12 else 'PM'}"


# ---------------------------------------------------------------------------------------------
# Data access (cached)
# ---------------------------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_con():
    return None if sf.offline_dir() else sf.connect()


@st.cache_data(ttl=600, show_spinner="Querying Snowflake…")
def load(view: str) -> tuple[pd.DataFrame, float]:
    return sf.read_view(get_con(), view)


def load_optional(view: str) -> pd.DataFrame | None:
    try:
        return load(view)[0]
    except Exception:  # view not built yet (e.g. SCD2) -> hide that tab
        return None


@st.cache_data(ttl=86400, show_spinner=False)
def area_geojson() -> dict | None:
    # Bundled copy first: Streamlit in Snowflake has no internet access without an integration.
    local = Path(__file__).resolve().parent / "community_areas.geojson"
    if local.exists():
        import json
        return json.loads(local.read_text())
    try:
        r = requests.get(AREAS_GEOJSON, timeout=30)
        r.raise_for_status()
        return r.json()
    except requests.RequestException:
        return None


@st.cache_data(ttl=600, show_spinner=False)
def gold_row_counts() -> pd.DataFrame | None:
    if sf.offline_dir():
        return None
    df, _ = sf.query(get_con(), """
        SELECT table_schema, table_name, table_type, row_count
        FROM TRAUMA.INFORMATION_SCHEMA.TABLES
        WHERE table_schema IN ('GOLD', 'SERVING') ORDER BY 1, 2""")
    return df


try:
    cal, t_cal = load("V_APP_SURGE_CALENDAR")
    areas, t_areas = load("V_APP_AREA_SUMMARY")
    weather, t_weather = load("V_APP_WEATHER_EFFECT")
    speed, t_speed = load("V_APP_CORRIDOR_SPEED")
    dvs, t_dvs = load("V_APP_DEMAND_VS_SPEED")
    daily, t_daily = load("V_APP_DAILY_CATCHMENT")
    recon, t_recon = load("V_APP_RECON")
except Exception as e:  # show the real reason instead of a blank page
    st.error(f"Could not read the serving views: {e}")
    st.info("Check the SF_* settings (app/README.md) and that warehouse/09_serving_views.sql ran.")
    st.stop()
hospital = load_optional("V_APP_HOSPITAL_SCD2")
TIMINGS = {"V_APP_SURGE_CALENDAR": t_cal, "V_APP_AREA_SUMMARY": t_areas,
           "V_APP_WEATHER_EFFECT": t_weather, "V_APP_CORRIDOR_SPEED": t_speed,
           "V_APP_DEMAND_VS_SPEED": t_dvs, "V_APP_DAILY_CATCHMENT": t_daily,
           "V_APP_RECON": t_recon}

for df in (cal, areas):
    df["in_ucm_catchment"] = df["in_ucm_catchment"].astype(str).str.lower().eq("true")
daily["day"] = pd.to_datetime(daily["day"])

# ---------------------------------------------------------------------------------------------
# Header and filters (one row, above everything)
# ---------------------------------------------------------------------------------------------
st.title("When does the South Side's trauma surge hit?")
src = ("offline CSV copy (rehearsal mode)" if sf.offline_dir()
       else f"Snowflake {sf.env('SF_DATABASE')}.{sf.env('SF_SCHEMA')} (live)")
st.caption("Team 2 · ADSP 31011 · UChicago Medicine Level I trauma catchment · "
           f"violent crime + injury crashes as trauma demand · public data, no patient records · "
           f"source: **{src}**")

f1, f2 = st.columns([1, 2])
scope = f1.segmented_control("Areas", ["UCM catchment", "All 77 areas"], default="UCM catchment")
measure_label = f2.segmented_control("Incidents", list(MEASURES), default=list(MEASURES)[0])
scope = scope or "UCM catchment"
m = MEASURES[measure_label or list(MEASURES)[0]]
rate_col = f"{m}_per_hour"
index_col = "surge_index" if m == "total" else f"{m}_surge_index"
in_scope = cal["in_ucm_catchment"] if scope == "UCM catchment" else pd.Series(True, cal.index)
c = cal[in_scope]
n_areas = c["area_number"].nunique()

# Scope-wide expected incidents per hour of week = sum of every area's rate in that hour.
by_how = c.groupby("hour_of_week")[rate_col].sum().reindex(range(168), fill_value=0)
avg_hour = by_how.mean()

# ---------------------------------------------------------------------------------------------
# KPI tiles
# ---------------------------------------------------------------------------------------------
k1, k2, k3, k4 = st.columns(4)
busiest, quietest = int(by_how.idxmax()), int(by_how.idxmin())
def night(h: int) -> str:
    """Midnight belongs to the night before: 'Sun 12 AM' -> 'Sat night · '."""
    return f"{DAYS[(h // 24 - 1) % 7]} night · " if h % 24 == 0 else ""


k1.metric("Busiest hour of the week", how_label(busiest),
          f"{night(busiest)}{by_how.max() / avg_hour:.2f}× an average hour",
          delta_color="off", delta_arrow="off",
          help=f"{by_how.max():.2f} incidents/hour across {n_areas} areas")
k2.metric("Quietest hour", how_label(quietest),
          f"{by_how.min() / avg_hour:.2f}× an average hour", delta_color="off", delta_arrow="off")
a_scope = areas[areas["in_ucm_catchment"]] if scope == "UCM catchment" else areas
tot_col = {"total": "total_incidents", "violent": "violent_total", "crash": "crash_total"}[m]
top_area = a_scope.sort_values(tot_col, ascending=False).iloc[0]
k3.metric("Most incidents (area)", top_area["area_name"],
          f"{top_area[tot_col] / a_scope[tot_col].sum():.1%} of the {len(a_scope)} areas",
          delta_color="off", delta_arrow="off")
pm_peak = [d * 24 + h for d in range(1, 6) for h in (16, 17, 18)]   # weekdays 4-7 PM
slow = (speed[speed["hour_of_week"].isin(pm_peak)].groupby("corridor_name")["avg_mph"].mean()
        .sort_values())
k4.metric("Slowest approach, weekdays 4–7 PM", slow.index[0], f"{slow.iloc[0]:.1f} mph",
          delta_color="off", delta_arrow="off",
          help=f"Lake Shore Dr: {slow.get('Lake Shore Dr', float('nan')):.1f} mph")

tabs = ["Surge calendar", "Map", "Plan a shift", "Approach roads", "Weather", "Trend"]
if hospital is not None:
    tabs.append("Hospital (SCD2)")
tabs.append("Data & reconciliation")
T = dict(zip(tabs, st.tabs(tabs), strict=True))

# ---------------------------------------------------------------------------------------------
# 1 · Surge calendar
# ---------------------------------------------------------------------------------------------
with T["Surge calendar"]:
    st.subheader(f"Expected incidents per hour · {scope} ({n_areas} areas)")
    grid = by_how.to_numpy().reshape(7, 24)
    fig = go.Figure(go.Heatmap(
        z=grid, x=[hour_label(h) for h in range(24)], y=DAYS, colorscale=SEQ, xgap=2, ygap=2,
        colorbar=dict(title="per hour", thickness=12),
        customdata=(grid / avg_hour).round(2),
        hovertemplate="%{y} %{x}<br>%{z:.2f} incidents/hour<br>%{customdata}× an average hour"
                      "<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(style(fig, 330), width="stretch")
    st.caption(f"Peak **{how_label(busiest)}** at {by_how.max():.2f}/hour "
               f"({by_how.max() / avg_hour:.2f}× average). Every weekday has a second peak in the "
               "mid-afternoon. Zero-incident hours are counted, so these are true hourly rates.")

    st.subheader("Surge index by area (1.0 = that area's average hour)")
    order = (c.groupby("area_name")[rate_col].mean().sort_values(ascending=False).index.tolist())
    piv = c.pivot_table(index="area_name", columns="hour_of_week", values=index_col).reindex(order)
    fig = go.Figure(go.Heatmap(
        z=piv.to_numpy(), x=[how_label(h) for h in piv.columns], y=piv.index, colorscale=DIV,
        zmid=1.0, zmin=0, zmax=2, colorbar=dict(title="× avg", thickness=12),
        hovertemplate="%{y}<br>%{x}<br>surge index %{z:.2f}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(tickvals=[how_label(d * 24) for d in range(7)],
                     ticktext=[f"{d} 12 AM" for d in DAYS])
    st.plotly_chart(style(fig, max(380, 18 * len(piv) + 80)), width="stretch")
    with st.expander("Table view"):
        tbl = c[["area_name", "hour_of_week", rate_col, index_col, "n_hours"]].copy()
        tbl.insert(2, "when", tbl["hour_of_week"].map(how_label))
        st.dataframe(tbl.sort_values(index_col, ascending=False), hide_index=True,
                     width="stretch")

# ---------------------------------------------------------------------------------------------
# 2 · Map
# ---------------------------------------------------------------------------------------------
with T["Map"]:
    left, right = st.columns([3, 1])
    pick = right.selectbox("Hour of week", ["All hours"] + [how_label(h) for h in range(168)],
                           index=0)
    if pick == "All hours":
        mp = areas.assign(value=areas[tot_col] / areas["n_hours"])
        label = "incidents per hour (all hours)"
    else:
        h = [how_label(x) for x in range(168)].index(pick)
        mp = cal[cal["hour_of_week"] == h].assign(value=lambda d: d[rate_col])
        label = f"incidents per hour, {pick}"
    mp = mp.assign(area_id=mp["area_number"].astype(int).astype(str))
    gj = area_geojson()
    if gj is None:
        left.warning("Could not download the community-area boundaries from the City portal.")
    else:
        fig = px.choropleth_map(
            mp, geojson=gj, locations="area_id", featureidkey="properties.area_numbe",
            color="value", color_continuous_scale=SEQ, hover_name="area_name",
            hover_data={"area_id": False, "value": ":.3f", "km_to_ucm": ":.1f"},
            labels={"value": "per hour", "km_to_ucm": "km to UCM"},
            map_style="carto-positron", center=dict(lat=41.80, lon=-87.66), zoom=9.6,
            opacity=0.85)
        fig.add_trace(go.Scattermap(lat=[UCM_LAT], lon=[UCM_LON], mode="markers+text",
                                    marker=dict(size=14, color="#c62f30"),
                                    text=["UChicago Medicine"], textposition="top right",
                                    hoverinfo="text", showlegend=False))
        fig.update_layout(coloraxis_colorbar=dict(title="per hour", thickness=12))
        left.plotly_chart(style(fig, 620), width="stretch")
    right.caption(f"Color = {label}. Red dot = UChicago Medicine. The catchment is the 24 South "
                  "Side areas within 8 km.")
    right.dataframe(mp.sort_values("value", ascending=False)[["area_name", "value"]].head(10)
                    .round(3).rename(columns={"area_name": "area", "value": "per hour"}),
                    hide_index=True, width="stretch")

# ---------------------------------------------------------------------------------------------
# 3 · Plan a shift: the staffing answer
# ---------------------------------------------------------------------------------------------
with T["Plan a shift"]:
    st.subheader("How busy is a shift, where does the load come from, and how fast are the roads?")
    p1, p2, p3 = st.columns([2, 1, 1])
    days = p1.multiselect("Days", DAYS, default=["Fri", "Sat"])
    start = p2.selectbox("Shift starts", list(range(24)), index=15, format_func=hour_label)
    length = p3.slider("Shift length (hours)", 1, 12, 12)
    hours = sorted({(DAYS.index(d) * 24 + start + i) % 168 for d in days for i in range(length)})
    if not hours:
        st.info("Pick at least one day.")
    else:
        exp_shift = by_how[hours].sum()
        per_hour = by_how[hours].mean()
        s1, s2, s3 = st.columns(3)
        s1.metric("Expected incidents in these hours (per week)", f"{exp_shift:.1f}")
        s2.metric("Per hour vs an average hour", f"{per_hour / avg_hour:.2f}×")
        s3.metric("Share of the week's incidents", f"{exp_shift / by_how.sum():.1%}",
                  f"in {len(hours) / 168:.1%} of the hours", delta_color="off", delta_arrow="off")
        b1, b2 = st.columns(2)
        top = (c[c["hour_of_week"].isin(hours)].groupby("area_name")[rate_col].sum()
               .sort_values(ascending=False).head(10).iloc[::-1])
        fig = go.Figure(go.Bar(x=top.values, y=top.index, orientation="h", marker_color=PAIR[0],
                               hovertemplate="%{y}: %{x:.2f} expected<extra></extra>"))
        fig.update_layout(title="Top areas in this shift (expected incidents per week)")
        b1.plotly_chart(style(fig, 380), width="stretch")
        sp = (speed[speed["hour_of_week"].isin(hours)].groupby("corridor_name")["avg_mph"].mean()
              .sort_values())
        fig = go.Figure(go.Bar(x=sp.values, y=sp.index, orientation="h",
                               marker_color=[CORRIDOR_COLORS.get(n, "#666666") for n in sp.index],
                               hovertemplate="%{y}: %{x:.1f} mph<extra></extra>"))
        fig.update_layout(title="Approach-corridor speed in these hours (mph)")
        b2.plotly_chart(style(fig, 380), width="stretch")
        st.caption("Rates are averages over 2015–2026 for incidents and Mar 2024–Apr 2026 "
                   "for road speed. Overnight speeds rest on few readings (60–90% missing).")

# ---------------------------------------------------------------------------------------------
# 4 · Approach roads
# ---------------------------------------------------------------------------------------------
with T["Approach roads"]:
    kind = st.segmented_control("Days", ["Weekdays", "Weekends"], default="Weekdays") or "Weekdays"
    dset = range(1, 6) if kind == "Weekdays" else (0, 6)
    s = speed[(speed["hour_of_week"] // 24).isin(dset)].assign(hr=lambda d: d["hour_of_week"] % 24)
    s = s.groupby(["corridor_name", "hr"], as_index=False)["avg_mph"].mean()
    fig = go.Figure()
    for name, color in CORRIDOR_COLORS.items():
        d = s[s["corridor_name"] == name]
        if d.empty:
            continue
        fig.add_trace(go.Scatter(x=d["hr"], y=d["avg_mph"], name=name, mode="lines",
                                 line=dict(color=color, width=2),
                                 hovertemplate=f"{name}<br>%{{x}}:00 · %{{y:.1f}} mph"
                                               "<extra></extra>"))
    fig.update_layout(title=f"Average speed by hour of day · {kind.lower()} (mph)",
                      hovermode="x unified")
    fig.update_xaxes(tickvals=list(range(0, 24, 3)),
                     ticktext=[hour_label(h) for h in range(0, 24, 3)])
    st.plotly_chart(style(fig, 400), width="stretch")

    st.subheader("Demand and road speed in the same hours")
    d = dvs.sort_values("hour_of_week")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        subplot_titles=("Catchment incidents per hour",
                                        "Average approach speed (mph)"))
    fig.add_trace(go.Scatter(x=d["hour_of_week"], y=d["catchment_incidents_per_hour"],
                             line=dict(color=PAIR[0], width=2), name="incidents/hour",
                             customdata=d["hour_of_week"].map(how_label),
                             hovertemplate="%{customdata}: %{y:.2f}/hour<extra></extra>"), 1, 1)
    fig.add_trace(go.Scatter(x=d["hour_of_week"], y=d["approach_mph"],
                             line=dict(color=PAIR[1], width=2), name="approach mph",
                             customdata=d["hour_of_week"].map(how_label),
                             hovertemplate="%{customdata}: %{y:.1f} mph<extra></extra>"), 2, 1)
    fig.update_xaxes(tickvals=[x * 24 for x in range(7)], ticktext=DAYS)
    fig.update_layout(showlegend=False)
    st.plotly_chart(style(fig, 460), width="stretch")
    r = d["catchment_incidents_per_hour"].corr(d["approach_mph"])
    st.caption(f"Correlation across the 168 hours of the week: r = {r:.2f}. Both follow the clock, "
               "so this is an association by time of day, not proof that slow roads cause delays. "
               "Two panels, not two y-axes, so neither scale distorts the other.")

# ---------------------------------------------------------------------------------------------
# 5 · Weather
# ---------------------------------------------------------------------------------------------
with T["Weather"]:
    season = st.segmented_control("Months", ["All months", "Jun–Aug only"], default="All months")
    w = weather if season != "Jun–Aug only" else weather[weather["month_group"] == "Jun-Aug"]
    wcol = {"total": "total_per_area_hour", "violent": "violent_per_area_hour",
            "crash": "crashes_per_area_hour"}[m]
    w = (w.assign(wx=w[wcol] * w["area_hours"])
         .groupby(["temp_band", "is_precip"], as_index=False)[["wx", "area_hours"]].sum())
    w["rate"] = w["wx"] / w["area_hours"]
    w["precip"] = w["is_precip"].astype(str).str.lower().map({"true": "Rain/snow", "false": "Dry"})
    fig = go.Figure()
    for name, color in zip(["Dry", "Rain/snow"], PAIR, strict=True):
        d = w[w["precip"] == name].sort_values("temp_band")
        fig.add_trace(go.Bar(x=d["temp_band"].str[3:], y=d["rate"], name=name, marker_color=color,
                             customdata=d["area_hours"],
                             hovertemplate="%{x} · " + name +
                             "<br>%{y:.3f} per area-hour<br>%{customdata:,} area-hours"
                             "<extra></extra>"))
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.08,
                      title=f"{measure_label} per catchment area-hour, by temperature")
    st.plotly_chart(style(fig, 420), width="stretch")
    dry = w[w["precip"] == "Dry"].set_index("temp_band")["rate"]
    if len(dry) >= 2:
        lift = dry.iloc[-1] / dry.iloc[0] - 1
        st.caption(f"Dry hours at {dry.index[-1][3:]}: **{lift:+.0%}** vs dry hours "
                   f"{dry.index[0][3:]}. Hot hours are also summer and daytime "
                   "hours; choose *Jun–Aug only* to compare within the warm season.")

# ---------------------------------------------------------------------------------------------
# 6 · Trend
# ---------------------------------------------------------------------------------------------
with T["Trend"]:
    lo, hi = daily["day"].min().date(), daily["day"].max().date()
    rng = st.slider("Dates", lo, hi, (max(lo, hi.replace(year=hi.year - 3)), hi), format="MMM YYYY")
    d = daily[(daily["day"].dt.date >= rng[0]) & (daily["day"].dt.date <= rng[1])]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=d["day"], y=d["total"], name="daily", mode="lines",
                             line=dict(color=SEQ[1], width=1),
                             hovertemplate="%{x|%a %b %d, %Y}: %{y} incidents<extra></extra>"))
    fig.add_trace(go.Scatter(x=d["day"], y=d["rolling_28d"], name="28-day average", mode="lines",
                             line=dict(color=PAIR[0], width=2),
                             hovertemplate="28-day avg %{y:.1f}<extra></extra>"))
    sd = d[d["is_surge_day"].astype(str).str.lower() == "true"]
    fig.add_trace(go.Scatter(x=sd["day"], y=sd["total"], name="surge day (> 2 SD)", mode="markers",
                             marker=dict(color=PAIR[1], size=8, line=dict(color="white", width=2)),
                             hovertemplate="%{x|%a %b %d, %Y}: %{y} (surge day)<extra></extra>"))
    fig.update_layout(title="Catchment trauma incidents per day", hovermode="x unified")
    st.plotly_chart(style(fig, 420), width="stretch")
    st.caption(f"{len(sd):,} surge days in this range (more than 2 standard deviations above the "
               "previous 28 days). Injury crashes are citywide only from Sep 2017, so earlier "
               "totals "
               "undercount crashes.")

# ---------------------------------------------------------------------------------------------
# 7 · Hospital SCD2 (only when the view exists)
# ---------------------------------------------------------------------------------------------
if hospital is not None:
    with T["Hospital (SCD2)"]:
        st.subheader("UChicago Medicine (CMS 140088): every version kept, with its effective dates")
        st.dataframe(hospital, hide_index=True, width="stretch")
        h = hospital.copy()
        if "ed_median_mins" in h and h["ed_median_mins"].notna().any():
            h["effective_start"] = pd.to_datetime(h["effective_start"])
            h = h[h["effective_start"].dt.year > 1900]
            fig = go.Figure(go.Scatter(x=h["effective_start"], y=h["ed_median_mins"],
                                       mode="lines+markers", line=dict(shape="hv", color=PAIR[0],
                                                                       width=2),
                                       marker=dict(size=8)))
            fig.update_layout(title="ED median time, OP_18b (minutes), by CMS release")
            st.plotly_chart(style(fig, 320), width="stretch")
        st.caption("Type 2: a change in a quarterly CMS release closes the old row and opens a new "
                   "one, so each fact hour joins the version that was true at that time.")

# ---------------------------------------------------------------------------------------------
# 8 · Data & reconciliation
# ---------------------------------------------------------------------------------------------
with T["Data & reconciliation"]:
    st.subheader("Prove the numbers: Snowflake vs the Databricks gold counts")
    r0 = recon.iloc[0]
    rows = [("Fact rows (77 areas × every hour)", EXPECTED["fact_rows"], int(r0["fact_rows"])),
            ("Grid check: areas × hours", int(r0["fact_rows"]), int(r0["expected_grid_rows"])),
            ("Violent incidents in a valid area", EXPECTED["violent_total"],
             int(r0["violent_total"])),
            ("Injury crashes", EXPECTED["crash_total"], int(r0["crash_total"])),
            ("Corridor-hours of road speed", EXPECTED["corridor_hours"], int(r0["corridor_hours"]))]
    rec = pd.DataFrame(rows, columns=["check", "expected", "snowflake"])
    rec["match"] = (rec["expected"] == rec["snowflake"]).map(
        {True: "✅ match", False: "❌ differs"})
    st.dataframe(rec, hide_index=True, width="stretch")
    if os.environ.get("TRAUMA_SHOW_COUNTS", "1") == "1":
        counts = gold_row_counts()
        if counts is not None:
            st.subheader("Tables and views in TRAUMA.GOLD and TRAUMA.SERVING")
            st.dataframe(counts, hide_index=True, width="stretch")
    st.subheader("Query time per serving view (first load; cached for 10 minutes)")
    st.dataframe(pd.DataFrame({"view": list(TIMINGS),
                               "seconds": [round(t, 2) for t in TIMINGS.values()]}),
                 hide_index=True, width="stretch")
    st.caption("Bronze = raw files in GCS · Silver = cleaned Parquet (Databricks) · "
               "Gold = star schema "
               "(Snowflake TRAUMA.GOLD) · Platinum = these serving views (TRAUMA.SERVING). "
               "The app signs in as a read-only role.")
