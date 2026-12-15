"""Queries that power every chart type in the visualization feature.

Table and column names come from the user, so every name is checked
against what actually exists in the database before it is put into SQL.
Values (limits, filter values) always go through ? placeholders.
"""
import logging
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

AGGREGATIONS = {"count": "COUNT", "sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX"}
FILTER_OPERATORS = {"=", "!=", ">", ">=", "<", "<="}
NUMERIC_TYPE_HINTS = ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")

# A whole-number column with at most this many different values also counts
# as a category (e.g. year, star rating 1-5), so it can be used to group bars.
CATEGORY_LIMIT = 20
# Whole numbers in this range are treated as years, so they can be a time axis.
YEAR_RANGE = (1800, 2100)
# Text like 2024-01-31, 1/31/2024, or 2024/01/31 (optionally with a time).
DATE_PATTERN = re.compile(r"^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}([ T].*)?$")

KIND_HELP = {
    "numeric": "a number column",
    "categorical": f"a category column (text, or whole numbers with at most {CATEGORY_LIMIT} different values)",
    "temporal": "a time column (dates or years)",
}


# ---------- helpers ----------

def _connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def _quote(name):
    """Quote a validated table or column name for SQL (handles spaces)."""
    return '"' + name.replace('"', '""') + '"'


def _is_numeric(declared_type):
    declared_type = (declared_type or "").upper()
    return any(hint in declared_type for hint in NUMERIC_TYPE_HINTS)


def _run(db_path, sql, params=()):
    connection = _connect(db_path)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _clean(value):
    """Turn NaN and NumPy numbers into JSON-friendly Python values."""
    if value is None:
        return None
    if isinstance(value, (float, np.floating)):
        return None if np.isnan(value) else round(float(value), 4)
    if isinstance(value, np.integer):
        return int(value)
    return value


def _require_column(columns, name, kind=None):
    """Check a column exists and, if kind is given, that it has the right data type.

    kind is "numeric", "categorical", or "temporal".
    """
    if not name:
        raise ValueError("Choose a column")
    if name not in columns:
        raise ValueError(f"Unknown column: {name}")
    if kind and not columns[name][kind]:
        raise ValueError(f"Column {name} can't be used here. Choose {KIND_HELP[kind]}.")


def _agg_expression(columns, agg, value):
    if agg not in AGGREGATIONS:
        raise ValueError(f"Unsupported aggregation: {agg}")
    if agg == "count":
        return "COUNT(*)"
    if not value:
        raise ValueError(f"Choose a value column for {agg}")
    _require_column(columns, value, kind="numeric")
    return f"{AGGREGATIONS[agg]}({_quote(value)})"


def _filter_condition(columns, filter_by):
    """Turn (column, operator, value) into a SQL condition and its parameter.

    Returns ("", []) when there is no filter.
    """
    if not filter_by:
        return "", []

    column, operator, value = filter_by
    _require_column(columns, column)
    if operator not in FILTER_OPERATORS:
        raise ValueError("Choose a filter operator")
    if value is None or str(value).strip() == "":
        raise ValueError("Enter a filter value")

    if not columns[column]["numeric"] and operator not in ("=", "!="):
        raise ValueError(f"Column {column} is text, so it can only be filtered with = or !=")

    if columns[column]["numeric"]:
        try:
            value = float(value)
        except ValueError as error:
            raise ValueError(f"Filter value for {column} must be a number") from error

    return f"{_quote(column)} {operator} ?", [value]


def _where(conditions):
    conditions = [condition for condition in conditions if condition]
    return " WHERE " + " AND ".join(conditions) if conditions else ""


# ---------- tables and columns ----------

def list_tables(db_path):
    """Return the names of all user tables in the database."""
    rows = _run(
        db_path,
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name",
    )
    return [row["name"] for row in rows]


def _looks_like_dates(values):
    """True if (nearly) all sample values are dates written like 2024-01-31."""
    text = [str(value).strip() for value in values]
    if not text or not all(DATE_PATTERN.match(value) for value in text):
        return False
    parsed = pd.to_datetime(pd.Series(text), errors="coerce", format="mixed")
    return parsed.notna().mean() >= 0.9


def _profile_column(connection, table, name, declared_type):
    """Work out how a column can be used: as a number, a category, or time."""
    column = _quote(name)
    numeric = _is_numeric(declared_type)
    whole_numbers = "INT" in (declared_type or "").upper()

    stats = connection.execute(
        f"SELECT COUNT(DISTINCT {column}) AS distinct_values, "
        f"MIN({column}) AS low, MAX({column}) AS high FROM {_quote(table)}"
    ).fetchone()
    distinct_values = stats["distinct_values"]

    if numeric:
        categorical = whole_numbers and distinct_values <= CATEGORY_LIMIT
        temporal = (
            whole_numbers and stats["low"] is not None
            and YEAR_RANGE[0] <= stats["low"] and stats["high"] <= YEAR_RANGE[1]
        )
    else:
        sample = [
            row[0] for row in connection.execute(
                f"SELECT {column} FROM {_quote(table)} WHERE {column} IS NOT NULL LIMIT 50"
            )
        ]
        temporal = _looks_like_dates(sample)
        categorical = not temporal

    return {
        "name": name,
        "type": declared_type,
        "numeric": numeric,
        "categorical": bool(categorical),
        "temporal": bool(temporal),
        "distinct_values": distinct_values,
    }


def get_columns(db_path, table):
    """Return each column's name, type, and which kinds of chart setting it fits.

    numeric: can be summed, averaged, plotted on an axis, or binned.
    categorical: can be used to group bars (text, or whole numbers with few values).
    temporal: can be the time axis of a trend (dates, or whole numbers that look like years).

    Raises LookupError if the table does not exist.
    """
    if table not in list_tables(db_path):
        raise LookupError(f"Unknown table: {table}")

    connection = _connect(db_path)
    try:
        rows = connection.execute(f"PRAGMA table_info({_quote(table)})").fetchall()
        return [_profile_column(connection, table, row["name"], row["type"]) for row in rows]
    finally:
        connection.close()


def _column_map(db_path, table):
    return {column["name"]: column for column in get_columns(db_path, table)}


# ---------- chart types ----------

def aggregate(db_path, table, group_by, agg="count", value=None, limit=20,
              sort_by="value", filter_by=None, other=False, share=False):
    """Grouped summary: one row per group with a count, sum, avg, min, or max.

    other=True adds one "Other" row summarizing every group past the limit,
    so the chart still covers all the data.
    share=True adds each group's percent of the total (count and sum only,
    since a percent of an average or a maximum has no meaning).
    """
    columns = _column_map(db_path, table)
    _require_column(columns, group_by, kind="categorical")
    expression = _agg_expression(columns, agg, value)
    condition, params = _filter_condition(columns, filter_by)
    if share and agg not in ("count", "sum"):
        raise ValueError("Share of total only works with count or sum")

    base_conditions = [f"{_quote(group_by)} IS NOT NULL", condition]
    order = "agg_value DESC, grp ASC" if sort_by == "value" else "grp ASC"
    sql = (
        f"SELECT {_quote(group_by)} AS grp, {expression} AS agg_value "
        f"FROM {_quote(table)}{_where(base_conditions)} "
        f"GROUP BY grp ORDER BY {order} LIMIT ?"
    )
    rows = _run(db_path, sql, params + [limit])
    data = [{"group": row["grp"], "value": _clean(row["agg_value"])} for row in rows]

    if other and data:
        # Summarize every row whose group is NOT one of the groups shown.
        shown = [row["group"] for row in data]
        placeholders = ", ".join("?" for _ in shown)
        rest_sql = (
            f"SELECT COUNT(DISTINCT {_quote(group_by)}) AS n, {expression} AS agg_value "
            f"FROM {_quote(table)}"
            f"{_where(base_conditions + [f'{_quote(group_by)} NOT IN ({placeholders})'])}"
        )
        rest = _run(db_path, rest_sql, params + shown)[0]
        if rest["n"]:
            data.append({"group": "Other", "value": _clean(rest["agg_value"]),
                         "groups_in_other": rest["n"]})

    if share:
        total_sql = (
            f"SELECT {expression} AS total FROM {_quote(table)}{_where(base_conditions)}"
        )
        total = _run(db_path, total_sql, params)[0]["total"] or 0
        for row in data:
            row["share"] = _clean(100 * (row["value"] or 0) / total) if total else None

    logger.debug("Aggregate %s: %s(%s) by %s -> %d groups (other=%s, share=%s)",
                 table, agg, value, group_by, len(data), other, share)
    return data


def compare_columns(db_path, table, group_by, values, agg="sum", limit=20,
                    sort_by="value", filter_by=None):
    """Compare several number columns of ONE table, side by side per group.

    Example: Part D spending next to Part B spending for each drug class.
    Sorted by the first value column.
    """
    columns = _column_map(db_path, table)
    _require_column(columns, group_by, kind="categorical")
    if agg == "count":
        raise ValueError("Comparing columns needs sum, avg, min or max, not count")
    values = list(dict.fromkeys(values or []))  # drop repeats, keep order
    if len(values) < 2:
        raise ValueError("Choose at least two number columns to compare")
    if len(values) > 4:
        raise ValueError("Choose at most four number columns to compare")
    expressions = [_agg_expression(columns, agg, value) for value in values]
    condition, params = _filter_condition(columns, filter_by)

    selected = ", ".join(f"{expr} AS v{i}" for i, expr in enumerate(expressions))
    order = "v0 DESC, grp ASC" if sort_by == "value" else "grp ASC"
    sql = (
        f"SELECT {_quote(group_by)} AS grp, {selected} "
        f"FROM {_quote(table)}"
        f"{_where([f'{_quote(group_by)} IS NOT NULL', condition])} "
        f"GROUP BY grp ORDER BY {order} LIMIT ?"
    )
    rows = _run(db_path, sql, params + [limit])
    data = [
        {"group": row["grp"], **{value: _clean(row[f"v{i}"]) for i, value in enumerate(values)}}
        for row in rows
    ]
    logger.debug("Compare columns %s: %s(%s) by %s -> %d groups", table, agg, values, group_by, len(data))
    return data


def trend(db_path, table, x, agg="sum", value=None, window=1, filter_by=None):
    """Trend over time: summarize by an ordered column, plus a rolling average."""
    columns = _column_map(db_path, table)
    _require_column(columns, x, kind="temporal")
    expression = _agg_expression(columns, agg, value)
    condition, params = _filter_condition(columns, filter_by)

    sql = (
        f"SELECT {_quote(x)} AS period, {expression} AS agg_value "
        f"FROM {_quote(table)}"
        f"{_where([f'{_quote(x)} IS NOT NULL', condition])} "
        f"GROUP BY period ORDER BY period"
    )
    rows = _run(db_path, sql, params)
    df = pd.DataFrame([tuple(row) for row in rows], columns=["period", "value"])
    if not columns[x]["numeric"]:
        # Dates stored as text: sort them as real dates, not as text.
        df["period"] = pd.to_datetime(df["period"], format="mixed")
        df = df.sort_values("period")
        df["period"] = df["period"].dt.strftime("%Y-%m-%d")
    df["rolling_avg"] = df["value"].rolling(window=window, min_periods=1).mean()

    data = [
        {"period": _clean(row.period), "value": _clean(row.value),
         "rolling_avg": _clean(row.rolling_avg)}
        for row in df.itertuples(index=False)
    ]
    logger.debug("Trend %s: %s(%s) by %s, window=%d -> %d periods",
                 table, agg, value, x, window, len(data))
    return data


def scatter_points(db_path, table, x, y, limit=1000, filter_by=None):
    """Scatter: two numeric columns, one point per row."""
    columns = _column_map(db_path, table)
    _require_column(columns, x, kind="numeric")
    _require_column(columns, y, kind="numeric")
    if x == y:
        raise ValueError("Choose two different columns")
    condition, params = _filter_condition(columns, filter_by)

    sql = (
        f"SELECT {_quote(x)}, {_quote(y)} FROM {_quote(table)}"
        f"{_where([f'{_quote(x)} IS NOT NULL', f'{_quote(y)} IS NOT NULL', condition])} "
        f"LIMIT ?"
    )
    data = [dict(row) for row in _run(db_path, sql, params + [limit])]
    logger.debug("Scatter %s: %s vs %s -> %d points", table, x, y, len(data))
    return data


def histogram(db_path, table, column, bins=10, filter_by=None):
    """Distribution: how many values of one numeric column fall in each range."""
    columns = _column_map(db_path, table)
    _require_column(columns, column, kind="numeric")
    condition, params = _filter_condition(columns, filter_by)

    sql = (
        f"SELECT {_quote(column)} AS v FROM {_quote(table)}"
        f"{_where([f'{_quote(column)} IS NOT NULL', condition])}"
    )
    values = [row["v"] for row in _run(db_path, sql, params)]
    if not values:
        return []

    counts, edges = np.histogram(values, bins=bins)
    data = [
        {
            # Zero-padded number keeps the bars in order on the chart.
            "bin": f"{i + 1:02d}: {edges[i]:.4g} to {edges[i + 1]:.4g}",
            "start": _clean(edges[i]),
            "end": _clean(edges[i + 1]),
            "count": int(counts[i]),
        }
        for i in range(len(counts))
    ]
    logger.debug("Histogram %s.%s: %d values, %d bins", table, column, len(values), bins)
    return data


def summary(db_path, table, filter_by=None):
    """Summary statistics: one row per column (missing values, mean, min, max...)."""
    columns = _column_map(db_path, table)
    condition, params = _filter_condition(columns, filter_by)

    sql = f"SELECT * FROM {_quote(table)}{_where([condition])}"
    rows = _run(db_path, sql, params)
    df = pd.DataFrame([tuple(row) for row in rows], columns=list(columns))

    data = []
    for name, info in columns.items():
        series = df[name]
        stats = {
            "column": name,
            "type": info["type"],
            "non_missing": int(series.notna().sum()),
            "missing": int(series.isna().sum()),
            "unique": int(series.nunique()),
            "mean": None, "median": None, "min": None, "max": None,
        }
        if info["numeric"]:
            numbers = pd.to_numeric(series, errors="coerce")
            stats.update({
                "mean": _clean(numbers.mean()),
                "median": _clean(numbers.median()),
                "min": _clean(numbers.min()),
                "max": _clean(numbers.max()),
            })
        data.append(stats)

    logger.debug("Summary %s: %d rows, %d columns", table, len(df), len(columns))
    return data


def compare(db_path, table, compare_table, group_by, agg="count", value=None,
            limit=20, sort_by="value", filter_by=None):
    """Compare two datasets: the same grouped summary from each table.

    Use it for raw vs. cleaned data, or two related datasets.
    """
    if compare_table == table:
        raise ValueError("Choose two different tables")

    all_groups = 100000
    first = aggregate(db_path, table, group_by, agg, value, all_groups, "group", filter_by)
    second = aggregate(db_path, compare_table, group_by, agg, value, all_groups, "group", filter_by)

    merged = pd.merge(
        pd.DataFrame(first, columns=["group", "value"]).rename(columns={"value": table}),
        pd.DataFrame(second, columns=["group", "value"]).rename(columns={"value": compare_table}),
        on="group", how="outer",
    )
    if sort_by == "value":
        merged = merged.sort_values([table, "group"], ascending=[False, True], na_position="last")
    else:
        merged = merged.sort_values("group")
    merged = merged.head(limit)

    data = [
        {"group": _clean(row["group"]), table: _clean(row[table]),
         compare_table: _clean(row[compare_table])}
        for _, row in merged.iterrows()
    ]
    logger.debug("Compare %s vs %s by %s -> %d groups", table, compare_table, group_by, len(data))
    return data


def clusters(db_path, table, x, y, k=3, limit=1000, filter_by=None):
    """Clustering: group points by similarity with k-means and label each point."""
    from sklearn.cluster import KMeans

    points = scatter_points(db_path, table, x, y, limit, filter_by)
    if len(points) < k:
        raise ValueError(f"Need at least {k} rows with both {x} and {y} to make {k} clusters")

    df = pd.DataFrame(points)
    spread = df[[x, y]].std(ddof=0)
    if (spread == 0).any():
        raise ValueError("Each column needs more than one distinct value to cluster")

    # Standardize so both columns count equally, whatever their units.
    scaled = (df[[x, y]] - df[[x, y]].mean()) / spread
    model = KMeans(n_clusters=k, n_init=10, random_state=42)
    labels = model.fit_predict(scaled)

    df["cluster"] = [f"Cluster {label + 1}" for label in labels]
    data = [
        {x: _clean(row[x]), y: _clean(row[y]), "cluster": row["cluster"]}
        for _, row in df.iterrows()
    ]
    logger.debug("Clusters %s: %s vs %s, k=%d -> %d points", table, x, y, k, len(data))
    return data