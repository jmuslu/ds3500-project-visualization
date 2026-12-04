"""Streamlit page: explore any stored dataset with charts."""
import os

import altair as alt
import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

CHART_TYPES = {
    "Grouped summary": "aggregate",
    "Trend over time": "trend",
    "Scatter plot": "scatter",
    "Distribution (histogram)": "histogram",
    "Summary statistics": "summary",
    "Compare two datasets": "compare",
    "Clusters": "clusters",
}
SUMMARIES = ["count", "sum", "avg", "min", "max"]
OPERATORS = ["=", "!=", ">", ">=", "<", "<="]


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
    """Show every column when hovering over a point or bar."""
    return [
        alt.Tooltip(field=c, type="quantitative" if pd.api.types.is_numeric_dtype(df[c]) else "nominal")
        for c in df.columns
    ]


def ordered_bars(df, x, y, color=None):
    """Bar chart that keeps the rows in the order the API returned them."""
    encoding = {
        "x": alt.X(field=x, type="nominal", sort=None, title=x),
        "y": alt.Y(field=y, type="quantitative", title=y),
        "tooltip": tooltips(df),
    }
    if color:
        encoding["color"] = alt.Color(field=color, type="nominal", title=color)
        encoding["xOffset"] = alt.XOffset(field=color, type="nominal")
    st.altair_chart(alt.Chart(df).mark_bar().encode(**encoding))


def ordered_lines(df, x, y, color=None):
    """Line chart that keeps the x values in the order the API returned them."""
    encoding = {
        "x": alt.X(field=x, type="ordinal", sort=None, title=x),
        "y": alt.Y(field=y, type="quantitative", title=y),
        "tooltip": tooltips(df),
    }
    if color:
        encoding["color"] = alt.Color(field=color, type="nominal", title=color)
    st.altair_chart(alt.Chart(df).mark_line(point=True).encode(**encoding))


def choose_summary(numeric_columns, key):
    """Dropdowns for a summary (count, sum, avg...) and, if needed, its value column."""
    agg = st.selectbox("Summary", SUMMARIES, key=f"{key}_agg")
    value = None
    if agg != "count":
        if not numeric_columns:
            st.warning("There are no numeric columns to summarize.")
            st.stop()
        value = st.selectbox("Value", numeric_columns, key=f"{key}_value")
    return agg, value


def require_numeric(numeric_columns, needed):
    if len(numeric_columns) < needed:
        st.warning(f"This chart needs at least {needed} numeric column(s).")
        st.stop()


st.title("Visualize a dataset")

tables = get_json("/visual/tables")
if not tables:
    st.info("No datasets yet. Upload one first.")
    st.stop()

table = st.selectbox("Dataset", tables)
columns = get_json(f"/visual/tables/{table}/columns")
all_columns = [c["name"] for c in columns]
numeric_columns = [c["name"] for c in columns if c["numeric"]]

chart_label = st.selectbox("Chart type", list(CHART_TYPES))
chart_type = CHART_TYPES[chart_label]
params = {"table": table, "chart_type": chart_type}

# ----- settings for the chosen chart type -----

if chart_type == "aggregate":
    params["group_by"] = st.selectbox("Group by", all_columns)
    params["agg"], value = choose_summary(numeric_columns, "aggregate")
    if value:
        params["value"] = value
    params["sort_by"] = st.selectbox("Sort by", ["value", "group"])
    params["limit"] = st.slider("Maximum groups", 5, 100, 20)
    style = st.selectbox("Show as", ["Bar", "Line"])

elif chart_type == "trend":
    params["x"] = st.selectbox("Time column (e.g. year or date)", all_columns)
    params["agg"], value = choose_summary(numeric_columns, "trend")
    if value:
        params["value"] = value
    params["window"] = st.selectbox("Rolling average window", [1, 3, 5, 7, 12])

elif chart_type in ("scatter", "clusters"):
    require_numeric(numeric_columns, 2)
    params["x"] = st.selectbox("X axis", numeric_columns, index=0)
    params["y"] = st.selectbox("Y axis", numeric_columns, index=1)
    if chart_type == "clusters":
        params["k"] = st.selectbox("Number of clusters", [2, 3, 4, 5, 6, 7, 8], index=1)
    params["limit"] = st.slider("Maximum points", 100, 10000, 1000, step=100)

elif chart_type == "histogram":
    require_numeric(numeric_columns, 1)
    params["column"] = st.selectbox("Column", numeric_columns)
    params["bins"] = st.slider("Number of bins", 2, 50, 10)

elif chart_type == "compare":
    other_tables = [t for t in tables if t != table]
    if not other_tables:
        st.info("Upload a second dataset to compare.")
        st.stop()
    params["compare_table"] = st.selectbox("Compare with", other_tables)
    other_columns = get_json(f"/visual/tables/{params['compare_table']}/columns")
    shared = [c for c in all_columns if c in {o["name"] for o in other_columns}]
    shared_numeric = [c for c in numeric_columns if c in shared]
    if not shared:
        st.warning("These datasets have no columns in common.")
        st.stop()
    params["group_by"] = st.selectbox("Group by (shared column)", shared)
    params["agg"], value = choose_summary(shared_numeric, "compare")
    if value:
        params["value"] = value
    params["sort_by"] = st.selectbox("Sort by", ["value", "group"])
    params["limit"] = st.slider("Maximum groups", 5, 100, 20)

# ----- optional filter, available for every chart type -----

with st.expander("Filter rows (optional)"):
    use_filter = st.checkbox("Only include rows where...")
    if use_filter:
        params["filter_column"] = st.selectbox("Column", all_columns, key="filter_column")
        params["filter_op"] = st.selectbox("Condition", OPERATORS, key="filter_op")
        params["filter_value"] = st.text_input("Value", key="filter_value")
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
    label = f"{params['agg']} of {params.get('value', 'rows')}"
    df = df.rename(columns={"group": params["group_by"], "value": label})
    if style == "Bar":
        ordered_bars(df, params["group_by"], label)
    else:
        ordered_lines(df, params["group_by"], label)

elif chart_type == "trend":
    long = df.melt(id_vars="period", value_vars=["value", "rolling_avg"],
                   var_name="series", value_name="amount")
    if params["window"] == 1:
        long = long[long["series"] == "value"]
    ordered_lines(long, "period", "amount", color="series")

elif chart_type == "scatter":
    st.scatter_chart(df, x=params["x"], y=params["y"])

elif chart_type == "clusters":
    st.scatter_chart(df, x=params["x"], y=params["y"], color="cluster")

elif chart_type == "histogram":
    ordered_bars(df, "bin", "count")

elif chart_type == "summary":
    st.dataframe(df)

elif chart_type == "compare":
    long = df.melt(id_vars="group", var_name="dataset", value_name="amount")
    ordered_bars(long, "group", "amount", color="dataset")

st.caption("Served from cache" if result.get("cached") else "Fresh from the database")
if chart_type != "summary":
    with st.expander("Show data"):
        st.dataframe(df)
