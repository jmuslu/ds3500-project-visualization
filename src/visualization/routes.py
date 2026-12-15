"""API endpoints for the visualization feature.

One endpoint, GET /visual/chart, serves every chart type. The chart_type
parameter decides which query runs, the same way the processing
endpoint's config decides which cleaning steps run.
"""
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from .import cache as cache_module
from .queries import (
    aggregate,
    clusters,
    compare,
    compare_columns,
    get_columns,
    histogram,
    list_tables,
    scatter_points,
    summary,
    trend,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/visual", tags=["visualizations"])

# Change this to the correct database file 
from src.database import DB_PATH  # noqa: E402  (shared with DatasetStorage; tests monkeypatch routes.DB_PATH)

ChartType = Literal["aggregate", "compare_columns", "trend", "scatter", "histogram",
                    "summary", "compare", "clusters"]
Aggregation = Literal["count", "sum", "avg", "min", "max"]
Operator = Literal["=", "!=", ">", ">=", "<", "<="]

DEFAULT_LIMITS = {"aggregate": 20, "compare_columns": 20, "compare": 20, "scatter": 1000, "clusters": 1000}


def _cache():
    return cache_module.visual_cache


@router.get("/tables")
def get_tables():
    """List the datasets (tables) that can be visualized."""
    tables = list_tables(DB_PATH)
    logger.info("Listed tables: %d", len(tables))
    return tables


@router.get("/tables/{table}/columns")
def get_table_columns(table: str):
    """List a table's columns and whether each one is numeric."""
    try:
        return get_columns(DB_PATH, table)
    except LookupError as error:
        logger.warning("Table not found: %s", table)
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/chart")
def get_chart(
    table: str,
    chart_type: ChartType,
    group_by: str | None = None,
    agg: Aggregation = "count",
    value: str | None = None,
    values: list[str] | None = Query(default=None),
    other: bool = False,
    share: bool = False,
    x: str | None = None,
    y: str | None = None,
    column: str | None = None,
    compare_table: str | None = None,
    sort_by: Literal["value", "group"] = "value",
    window: int = Query(default=1, ge=1, le=24),
    bins: int = Query(default=10, ge=2, le=50),
    k: int = Query(default=3, ge=2, le=8),
    limit: int | None = Query(default=None, ge=1, le=10000),
    filter_column: str | None = None,
    filter_op: Operator | None = None,
    filter_value: str | None = None,
):
    """Return the data for one chart. The settings used depend on chart_type."""
    params = {
        "table": table, "chart_type": chart_type, "group_by": group_by, "agg": agg,
        "value": value, "values": values, "other": other, "share": share, "x": x, "y": y, "column": column, "compare_table": compare_table,
        "sort_by": sort_by, "window": window, "bins": bins, "k": k, "limit": limit,
        "filter_column": filter_column, "filter_op": filter_op, "filter_value": filter_value,
    }
    tables = [table] + ([compare_table] if compare_table else [])

    cached = _cache().get(tables, params)
    if cached is not None:
        logger.info("Visual cache hit: %s on %s", chart_type, table)
        return {**cached, "cached": True}

    filter_by = (filter_column, filter_op, filter_value) if filter_column else None
    limit = limit or DEFAULT_LIMITS.get(chart_type, 1000)

    try:
        if chart_type == "aggregate":
            data = aggregate(DB_PATH, table, group_by, agg, value, limit, sort_by, filter_by,
                             other, share)
        elif chart_type == "compare_columns":
            data = compare_columns(DB_PATH, table, group_by, values, agg, limit, sort_by, filter_by)
        elif chart_type == "trend":
            data = trend(DB_PATH, table, x, agg, value, window, filter_by)
        elif chart_type == "scatter":
            data = scatter_points(DB_PATH, table, x, y, limit, filter_by)
        elif chart_type == "histogram":
            data = histogram(DB_PATH, table, column, bins, filter_by)
        elif chart_type == "summary":
            data = summary(DB_PATH, table, filter_by)
        elif chart_type == "compare":
            if not compare_table:
                raise ValueError("Choose a table to compare with")
            data = compare(DB_PATH, table, compare_table, group_by, agg, value,
                           limit, sort_by, filter_by)
        else:
            data = clusters(DB_PATH, table, x, y, k, limit, filter_by)
    except LookupError as error:
        logger.warning("Table not found: %s", error)
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        logger.warning("Invalid %s request: %s", chart_type, error)
        raise HTTPException(status_code=400, detail=str(error)) from error

    response = {"table": table, "chart_type": chart_type, "data": data}
    _cache().set(tables, params, response)
    logger.info("Built %s chart for %s: rows=%d", chart_type, table, len(data))
    return {**response, "cached": False}
