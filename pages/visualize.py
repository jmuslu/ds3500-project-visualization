"""Streamlit page: explore any stored dataset with charts.

Labels and titles use Title Case; table, column and drug names are shown exactly
as they are stored. Colors come from one fixed palette, assigned in
the same order everywhere, so the same position always gets the same color.
"""
import os

import altair as alt
import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

# One palette for every chart, always used in this order (colorblind-checked).
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MAIN_COLOR = PALETTE[0]   # single-series charts (bars, lines, histogram, scatter)
OTHER_COLOR = "#a6a6a6"   # the "Other" group is always gray, so it never looks like a real group
MAX_PIE_GROUPS = 7        # 7 groups + OTHER = 8 slices, one per palette color

CHART_TYPES = {
    "Grouped Summary": "aggregate",
    "Compare Columns": "compare_columns",
    "Trend Over Time": "trend",
    "Scatter Plot": "scatter",
    "Distribution (Histogram)": "histogram",
    "Summary Statistics": "summary",
    "Compare Two Datasets": "compare",
    "Clusters": "clusters",
}
SUMMARIES = ["count", "sum", "avg", "min", "max"]
SUMMARY_LABELS = {"count": "Count", "sum": "Sum", "avg": "Average", "min": "Minimum", "max": "Maximum"}
OPERATORS = ["=", "!=", ">", ">=", "<", "<="]


SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "into", "of", "on", "or", "the", "to"}


def title_case(text):
    """Capitalize the first letter of each word (small words like "of" stay lowercase).

    Only the first letter changes, so names like GLP-1 or total_spending_2024 are kept.
    """
    words = str(text).split(" ")
    return " ".join(
        w if (i > 0 and w.lower() in SMALL_WORDS) else w[:1].upper() + w[1:]
        for i, w in enumerate(words)
    )


def get_json(path, params=None):
    """Call the API and stop the page with a clear message on errors."""
    try:
        response = requests.get(f"{API_URL}{path}", params=params, timeout=30)
    except requests.RequestException:
        st.error("Can't reach the API. Is the FastAPI server running?")
        st.stop()

    if response.status_code != 200:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        st.error(f"Error {response.status_code}: {detail}")
        st.stop()
    return response.json()


def tooltips(df):
    """Show every column when hovering over a mark."""
    return [
        alt.Tooltip(
            field=c,
            type="quantitative" if pd.api.types.is_numeric_dtype(df[c]) else "nominal",
            title=c,
            format=",.2f" if pd.api.types.is_float_dtype(df[c]) else "",
        )
        for c in df.columns
        if c != "group_color"
    ]


def series_scale(names):
    """Give each series the next palette color, in order; Other is always gray."""
    colors, slot = [], 0
    for name in names:
        if name == "Other":
            colors.append(OTHER_COLOR)
        else:
            colors.append(PALETTE[slot % len(PALETTE)])
            slot += 1
    return alt.Scale(domain=list(names), range=colors)


def draw(chart):
    st.altair_chart(chart, width="stretch")


def bars(df, category, value, color=None, category_title=None, value_title=None):
    """Horizontal bars, one per category, in the order the API returned them.

    Horizontal so long names (like drug classes) are always fully readable.
    """
    groups = df[category].nunique()
    series = df[color].nunique() if color else 1
    encoding = {
        "y": alt.Y(field=category, type="nominal", sort=None, title=None,
                   axis=alt.Axis(labelLimit=320)),
        "x": alt.X(field=value, type="quantitative", title=value_title or value),
        "tooltip": tooltips(df),
    }
    if color:
        names = list(dict.fromkeys(df[color]))
        encoding["color"] = alt.Color(field=color, type="nominal", title=title_case(color),
                                      scale=series_scale(names), sort=names,
                                      legend=alt.Legend(orient="top"))
        encoding["yOffset"] = alt.YOffset(field=color, type="nominal", sort=names)
    elif "group_color" in df.columns:
        encoding["color"] = alt.Color(field="group_color", type="nominal", scale=None, legend=None)
    else:
        encoding["color"] = alt.value(MAIN_COLOR)
    title = alt.TitleParams(f"By {category_title or category}", anchor="start",
                            fontSize=13, fontWeight="normal", color="#666666")
    chart = alt.Chart(df, height=max(160, groups * (14 * series + 12)), title=title)
    chart = chart.mark_bar(cornerRadiusEnd=4)
    draw(chart.encode(**encoding))


def histogram_bars(df, value_title):
    """Vertical bars for a histogram: ranges run left to right, low to high."""
    encoding = {
        "x": alt.X(field="bin", type="nominal", sort=None, title=value_title,
                   axis=alt.Axis(labelAngle=-40, labelLimit=200)),
        "y": alt.Y(field="count", type="quantitative", title="Number of Rows"),
        "tooltip": tooltips(df),
        "color": alt.value(MAIN_COLOR),
    }
    draw(alt.Chart(df).mark_bar(cornerRadiusEnd=4).encode(**encoding))


def lines(df, x, y, color=None, x_title=None, y_title=None):
    """Line chart that keeps the x values in the order the API returned them."""
    encoding = {
        "x": alt.X(field=x, type="ordinal", sort=None, title=x_title or x,
                   axis=alt.Axis(labelAngle=-40, labelLimit=180)),
        "y": alt.Y(field=y, type="quantitative", title=y_title or y),
        "tooltip": tooltips(df),
    }
    if color:
        names = list(dict.fromkeys(df[color]))
        encoding["color"] = alt.Color(field=color, type="nominal", title=title_case(color),
                                      scale=series_scale(names), sort=names,
                                      legend=alt.Legend(orient="top"))
    else:
        encoding["color"] = alt.value(MAIN_COLOR)
    draw(alt.Chart(df).mark_line(point=alt.OverlayMarkDef(size=60), strokeWidth=2).encode(**encoding))


def pie(df, group_column):
    """Pie chart of each group's share of the total, largest slice first."""
    names = list(df[group_column])
    df = df.assign(order=range(len(df)))
    chart = alt.Chart(df).mark_arc(stroke="white", strokeWidth=2).encode(
        theta=alt.Theta(field="share", type="quantitative", stack=True),
        color=alt.Color(field=group_column, type="nominal", title=group_column,
                        scale=series_scale(names), sort=names,
                        legend=alt.Legend(labelLimit=360)),
        order=alt.Order(field="order", type="quantitative"),
        tooltip=tooltips(df.drop(columns="order")),
    )
    draw(chart)


def scatter(df, x, y, color=None):
    encoding = {
        "x": alt.X(field=x, type="quantitative", title=x),
        "y": alt.Y(field=y, type="quantitative", title=y),
        "tooltip": tooltips(df),
    }
    if color:
        names = sorted(df[color].unique())
        encoding["color"] = alt.Color(field=color, type="nominal", title=title_case(color),
                                      scale=series_scale(names), sort=names,
                                      legend=alt.Legend())
    else:
        encoding["color"] = alt.value(MAIN_COLOR)
    draw(alt.Chart(df).mark_circle(size=70, opacity=0.8, stroke="white", strokeWidth=1)
         .encode(**encoding))


def pick_column(label, options, key=None, index=0):
    """A dropdown of table or column names, shown exactly as they are stored."""
    return st.selectbox(label, options, index=index, key=key)


def choose_summary(numeric_columns, key, allowed=SUMMARIES):
    """Dropdowns for a summary (count, sum, avg...) and, if needed, its value column."""
    agg = st.selectbox("Summary", allowed, key=f"{key}_agg", format_func=SUMMARY_LABELS.get)
    value = None
    if agg != "count":
        if not numeric_columns:
            st.warning("There are no number columns to summarize.")
            st.stop()
        value = pick_column("Value", numeric_columns, key=f"{key}_value")
    return agg, value


def default_pair(numeric_columns):
    """Start with Part D vs Part B spending if the table has both; else the first two."""
    preferred = ["partd_spending_2024", "partb_spending_2024"]
    if all(c in numeric_columns for c in preferred):
        return preferred
    return numeric_columns[:2]


def require_columns(options, needed, kind):
    """Stop with a clear message if the dataset lacks the right kind of column."""
    if len(options) < needed:
        st.warning(f"This chart needs at least {needed} {kind} column(s), "
                   "and this dataset doesn't have enough.")
        st.stop()


def show_table(df):
    """Show a data table."""
    st.dataframe(df, width="stretch")


st.title("Visualizing Healthcare Datasets")

tables = get_json("/visual/tables")
if not tables:
    st.info("No datasets yet. Upload one first.")
    st.stop()

table = pick_column("Dataset", tables)
columns = get_json(f"/visual/tables/{table}/columns")
all_columns = [c["name"] for c in columns]
numeric_columns = [c["name"] for c in columns if c["numeric"]]
category_columns = [c["name"] for c in columns if c["categorical"]]
time_columns = [c["name"] for c in columns if c["temporal"]]


def kinds(column):
    labels = [label for key, label in
              [("numeric", "Number"), ("categorical", "Category"), ("temporal", "Time")]
              if column[key]]
    return ", ".join(labels) or "None"


with st.expander("How Each Column Can Be Used"):
    show_table(pd.DataFrame([
        {"Column": c["name"], "Stored As": c["type"], "Can Be Used As": kinds(c),
         "Different Values": c["distinct_values"]}
        for c in columns
    ]))
    st.caption(
        "Number: summed, averaged, plotted, or binned. "
        "Category: used to group bars (text, or whole numbers with few values). "
        "Time: the x-axis of a trend (dates or years)."
    )

# Only offer chart types this dataset has the right kinds of columns for.
CHART_REQUIREMENTS = {
    "Grouped Summary": (len(category_columns) >= 1, "needs a category column"),
    "Compare Columns": (len(category_columns) >= 1 and len(numeric_columns) >= 2,
                        "needs a category column and two number columns"),
    "Trend Over Time": (len(time_columns) >= 1, "needs a time column (dates or years)"),
    "Scatter Plot": (len(numeric_columns) >= 2, "needs two number columns"),
    "Distribution (Histogram)": (len(numeric_columns) >= 1, "needs a number column"),
    "Summary Statistics": (True, ""),
    "Compare Two Datasets": (len(tables) >= 2, "needs a second dataset"),
    "Clusters": (len(numeric_columns) >= 2, "needs two number columns"),
}
available = [label for label, (ok, _) in CHART_REQUIREMENTS.items() if ok]
unavailable = [f"{label} ({reason})" for label, (ok, reason) in CHART_REQUIREMENTS.items() if not ok]

chart_label = st.selectbox("Chart Type", available)
if unavailable:
    st.caption("Not available for this dataset: " + "; ".join(unavailable))
chart_type = CHART_TYPES[chart_label]
params = {"table": table, "chart_type": chart_type}

# ----- settings for the chosen chart type -----

if chart_type == "aggregate":
    require_columns(category_columns, 1, "category")
    params["group_by"] = pick_column("Group by (Category)", category_columns)
    style = st.selectbox("Show as", ["Bar", "Line", "Pie"])

    if style == "Pie":
        # A pie shows parts of a whole, so it needs a count or a sum, every group
        # included (the rest go into Other), and few enough slices to tell apart.
        params["agg"], value = choose_summary(numeric_columns, "aggregate", ["count", "sum"])
        params["limit"] = st.slider("Largest Groups to Show (The Rest Become Other)",
                                    2, MAX_PIE_GROUPS, 5)
        params["sort_by"] = "value"
        params["other"] = True
        params["share"] = True
    else:
        params["agg"], value = choose_summary(numeric_columns, "aggregate")
        params["sort_by"] = st.selectbox("Sort by", ["value", "group"], format_func=title_case)
        params["limit"] = st.slider("Maximum Groups", 5, 100, 20)
        params["other"] = st.checkbox("Group the Rest into Other",
                                      help="Adds one bar summarizing every group past the limit.")
        if params["agg"] in ("count", "sum"):
            params["share"] = st.checkbox("Show as % of Total")
    if value:
        params["value"] = value

elif chart_type == "compare_columns":
    require_columns(numeric_columns, 2, "number")
    params["group_by"] = pick_column("Group by (Category)", category_columns)
    params["agg"] = st.selectbox("Summary", ["sum", "avg", "min", "max"], format_func=SUMMARY_LABELS.get)
    params["values"] = st.multiselect("Number Columns to Compare (2 to 4)", numeric_columns,
                                      default=default_pair(numeric_columns), max_selections=4,
                                      )
    if len(params["values"]) < 2:
        st.info("Choose at least two number columns.")
        st.stop()
    params["sort_by"] = st.selectbox("Sort by", ["value", "group"], format_func=title_case,
                                     help="Value sorts by the first column chosen.")
    params["limit"] = st.slider("Maximum Groups", 5, 50, 10)

elif chart_type == "trend":
    require_columns(time_columns, 1, "time (dates or years)")
    params["x"] = pick_column("Time Column", time_columns)
    trend_values = [c for c in numeric_columns if c != params["x"]]
    params["agg"], value = choose_summary(trend_values, "trend")
    if value:
        params["value"] = value
    params["window"] = st.selectbox("Rolling Average Window", [1, 3, 5, 7, 12])

elif chart_type in ("scatter", "clusters"):
    require_columns(numeric_columns, 2, "number")
    params["x"] = pick_column("X Axis", numeric_columns, index=0)
    params["y"] = pick_column("Y Axis", numeric_columns, index=1)
    if chart_type == "clusters":
        params["k"] = st.selectbox("Number of Clusters", [2, 3, 4, 5, 6, 7, 8], index=1)
    params["limit"] = st.slider("Maximum Points", 100, 10000, 1000, step=100)

elif chart_type == "histogram":
    require_columns(numeric_columns, 1, "number")
    params["column"] = pick_column("Column (Number)", numeric_columns)
    params["bins"] = st.slider("Number of Bins", 2, 50, 10)

elif chart_type == "compare":
    other_tables = [t for t in tables if t != table]
    params["compare_table"] = pick_column("Compare With", other_tables)
    other_columns = get_json(f"/visual/tables/{params['compare_table']}/columns")
    other_categories = {o["name"] for o in other_columns if o["categorical"]}
    other_numeric = {o["name"] for o in other_columns if o["numeric"]}
    shared_categories = [c for c in category_columns if c in other_categories]
    shared_numeric = [c for c in numeric_columns if c in other_numeric]
    if not shared_categories:
        st.warning("These datasets have no category column in common to group by.")
        st.stop()
    params["group_by"] = pick_column("Group by (Shared Category)", shared_categories)
    params["agg"], value = choose_summary(shared_numeric, "compare")
    if value:
        params["value"] = value
    params["sort_by"] = st.selectbox("Sort by", ["value", "group"], format_func=title_case)
    params["limit"] = st.slider("Maximum Groups", 5, 100, 20)

# ----- optional filter, available for every chart type -----

with st.expander("Filter Rows (Optional)"):
    use_filter = st.checkbox("Only Include Rows Where...")
    if use_filter:
        params["filter_column"] = pick_column("Column", all_columns, key="filter_column")
        is_number = params["filter_column"] in numeric_columns
        # Text can only be matched exactly; greater/less than only makes sense for numbers.
        allowed = OPERATORS if is_number else ["=", "!="]
        params["filter_op"] = st.selectbox("Condition", allowed, key="filter_op")
        params["filter_value"] = st.text_input("Value (matches the Data Exactly)", key="filter_value")
        if not params["filter_value"]:
            st.info("Enter a value to apply the filter.")
            st.stop()

# ----- request the data and draw the chart -----

result = get_json("/visual/chart", params)
df = pd.DataFrame(result["data"])
if df.empty:
    st.info("No rows match these settings.")
    st.stop()

if chart_type == "aggregate":
    group = params["group_by"]
    label = f"{SUMMARY_LABELS[params['agg']]} of {params.get('value', 'Rows')}"
    df = df.rename(columns={"group": group, "value": label})
    if style == "Pie":
        pie(df, group)
        st.caption("Each slice is a group's share of the total. Gray is every other group combined.")
    else:
        y = "share" if params.get("share") else label
        y_title = f"% of Total {label}" if params.get("share") else label
        if "Other" in set(df[group]):
            df["group_color"] = [OTHER_COLOR if g == "Other" else MAIN_COLOR for g in df[group]]
        if style == "Bar":
            bars(df, group, y, value_title=y_title)
        else:
            lines(df.drop(columns="group_color", errors="ignore"), group, y, y_title=y_title)
    if "groups_in_other" in df.columns:
        count = int(df["groups_in_other"].dropna().iloc[0])
        st.caption(f"Other combines {count} smaller groups.")
    df = df.drop(columns=["group_color", "groups_in_other"], errors="ignore")

elif chart_type == "compare_columns":
    long = df.melt(id_vars="group", var_name="column", value_name="amount")
    bars(long, "group", "amount", color="column",
         category_title=params["group_by"], value_title=f"{SUMMARY_LABELS[params['agg']]} per Group")

elif chart_type == "trend":
    long = df.melt(id_vars="period", value_vars=["value", "rolling_avg"],
                   var_name="series", value_name="amount")
    long["series"] = long["series"].map({"value": "Value", "rolling_avg": "Rolling Average"})
    if params["window"] == 1:
        long = long[long["series"] == "Value"]
    lines(long, "period", "amount", color="series", x_title=params["x"],
          y_title=f"{SUMMARY_LABELS[params['agg']]} of {params.get('value', 'Rows')}")

elif chart_type == "scatter":
    scatter(df, params["x"], params["y"])

elif chart_type == "clusters":
    scatter(df, params["x"], params["y"], color="cluster")

elif chart_type == "histogram":
    histogram_bars(df, f"{params['column']} Range")

elif chart_type == "summary":
    show_table(df)

elif chart_type == "compare":
    long = df.melt(id_vars="group", var_name="dataset", value_name="amount")
    bars(long, "group", "amount", color="dataset", category_title=params["group_by"])

st.caption("Served from cache" if result.get("cached") else "Fresh from the database")
if chart_type != "summary":
    with st.expander("Show Data"):
        show_table(df)
