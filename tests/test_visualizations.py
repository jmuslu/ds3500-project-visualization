import sqlite3

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import main
from src.visualization import cache as cache_module
from src.visualization import routes as visual_routes
from src.visualization.cache import VisualCache


@pytest.fixture
def visual_client(tmp_path, monkeypatch):
    """A test client using a temporary database with two small tables."""
    db_path = tmp_path / "visual_test.db"
    raw = pd.DataFrame({
        "state": ["MA", "MA", "NY", "NY", "CA"],
        "year": [2020, 2021, 2020, 2021, 2020],
        "amount": [10.0, 20.0, 5.0, 7.0, 100.0],
    })
    with sqlite3.connect(db_path) as connection:
        raw.to_sql("spending", connection, index=False)
        raw[raw["state"] != "CA"].to_sql("spending_cleaned", connection, index=False)

    monkeypatch.setattr(visual_routes, "DB_PATH", str(db_path))
    monkeypatch.setattr(cache_module, "visual_cache", VisualCache())
    with TestClient(main.app) as client:
        yield client, db_path


def chart(client, **params):
    return client.get("/visual/chart", params=params)


def test_grouped_average(visual_client):
    client, _ = visual_client
    response = chart(client, table="spending", chart_type="aggregate",
                     group_by="state", agg="avg", value="amount")

    assert response.status_code == 200
    body = response.json()
    assert body["data"] == [
        {"group": "CA", "value": 100.0},
        {"group": "MA", "value": 15.0},
        {"group": "NY", "value": 6.0},
    ]
    assert body["cached"] is False


def test_cache_hit_and_invalidation(visual_client):
    client, db_path = visual_client
    params = {"table": "spending", "chart_type": "aggregate",
              "group_by": "state", "agg": "sum", "value": "amount"}

    first = chart(client, **params).json()
    second = chart(client, **params).json()
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["data"] == first["data"]

    with sqlite3.connect(db_path) as connection:
        connection.execute("INSERT INTO spending VALUES ('NY', 2022, 200.0)")
    cache_module.visual_cache.invalidate_table("spending")

    third = chart(client, **params).json()
    assert third["cached"] is False
    assert third["data"][0] == {"group": "NY", "value": 212.0}


def test_trend_rolling_average(visual_client):
    client, _ = visual_client
    response = chart(client, table="spending", chart_type="trend",
                     x="year", agg="sum", value="amount", window=2)

    assert response.status_code == 200
    assert response.json()["data"] == [
        {"period": 2020, "value": 115.0, "rolling_avg": 115.0},
        {"period": 2021, "value": 27.0, "rolling_avg": 71.0},
    ]


def test_filter_and_histogram(visual_client):
    client, _ = visual_client
    filtered = chart(client, table="spending", chart_type="aggregate", group_by="state",
                     filter_column="amount", filter_op=">", filter_value="8")
    assert filtered.json()["data"] == [
        {"group": "MA", "value": 2},
        {"group": "CA", "value": 1},
    ]

    histogram = chart(client, table="spending", chart_type="histogram",
                      column="amount", bins=4)
    assert histogram.status_code == 200
    assert sum(row["count"] for row in histogram.json()["data"]) == 5


def test_compare_raw_and_cleaned(visual_client):
    client, _ = visual_client
    params = {"table": "spending", "chart_type": "compare", "compare_table": "spending_cleaned",
              "group_by": "state", "agg": "count"}

    response = chart(client, **params)
    assert response.status_code == 200
    assert response.json()["data"][0] == {"group": "MA", "spending": 2, "spending_cleaned": 2}
    assert {"group": "CA", "spending": 1, "spending_cleaned": None} in response.json()["data"]

    assert chart(client, **params).json()["cached"] is True
    cache_module.visual_cache.invalidate_table("spending_cleaned")
    assert chart(client, **params).json()["cached"] is False


def test_summary_and_clusters(visual_client):
    client, _ = visual_client
    summary = chart(client, table="spending", chart_type="summary").json()["data"]
    amount = next(row for row in summary if row["column"] == "amount")
    assert amount["mean"] == 28.4
    assert amount["missing"] == 0

    clusters = chart(client, table="spending", chart_type="clusters",
                     x="year", y="amount", k=2).json()["data"]
    assert len(clusters) == 5
    assert {row["cluster"] for row in clusters} == {"Cluster 1", "Cluster 2"}


def test_invalid_requests(visual_client):
    client, _ = visual_client

    assert chart(client, table="nope", chart_type="aggregate", group_by="state").status_code == 404
    assert chart(client, table="spending", chart_type="aggregate", group_by="bad").status_code == 400
    assert chart(client, table="spending", chart_type="aggregate", group_by="year",
                 agg="sum", value="state").status_code == 400
    assert chart(client, table="spending", chart_type="aggregate", group_by="state",
                 filter_column="amount", filter_op=">", filter_value="abc").status_code == 400
    assert chart(client, table="spending", chart_type="pie").status_code == 422
    assert chart(client, table="spending", chart_type="histogram",
                 column="amount", bins=1).status_code == 422


def test_columns_report_how_they_can_be_used(visual_client):
    client, _ = visual_client
    columns = {c["name"]: c for c in client.get("/visual/tables/spending/columns").json()}

    assert columns["state"]["categorical"] and not columns["state"]["numeric"]
    assert columns["year"]["numeric"] and columns["year"]["temporal"]
    assert columns["amount"]["numeric"] and not columns["amount"]["categorical"]


def test_wrong_data_types_are_rejected(visual_client):
    client, _ = visual_client

    # A histogram needs a number column, not text.
    assert chart(client, table="spending", chart_type="histogram", column="state").status_code == 400
    # A trend needs a time column (dates or years).
    assert chart(client, table="spending", chart_type="trend", x="state").status_code == 400
    # Bars must be grouped by a category, not a continuous number like amount.
    assert chart(client, table="spending", chart_type="aggregate", group_by="amount").status_code == 400
    # Text can only be filtered with = or !=.
    assert chart(client, table="spending", chart_type="aggregate", group_by="state",
                 filter_column="state", filter_op=">", filter_value="MA").status_code == 400

def test_top_groups_with_other(visual_client):
    client, _ = visual_client
    body = chart(client, table="spending", chart_type="aggregate", group_by="state",
                 agg="sum", value="amount", limit=1, other=True).json()

    # CA is the top group; MA (30) and NY (12) are rolled into "Other".
    assert body["data"] == [
        {"group": "CA", "value": 100.0},
        {"group": "Other", "value": 42.0, "groups_in_other": 2},
    ]


def test_share_of_total(visual_client):
    client, _ = visual_client
    body = chart(client, table="spending", chart_type="aggregate", group_by="state",
                 agg="sum", value="amount", limit=1, other=True, share=True).json()

    shares = [row["share"] for row in body["data"]]
    assert shares[0] == pytest.approx(100 * 100 / 142, abs=0.001)
    assert sum(shares) == pytest.approx(100, abs=0.001)

    # A percent of an average has no meaning, so it is rejected.
    assert chart(client, table="spending", chart_type="aggregate", group_by="state",
                 agg="avg", value="amount", share=True).status_code == 400


def test_compare_columns(visual_client):
    client, db_path = visual_client
    with sqlite3.connect(db_path) as connection:
        pd.DataFrame({
            "drug_class": ["Heart", "Heart", "Diabetes"],
            "part_d": [10.0, 5.0, 40.0],
            "part_b": [1.0, 2.0, 0.0],
        }).to_sql("by_part", connection, index=False)

    body = client.get("/visual/chart", params={
        "table": "by_part", "chart_type": "compare_columns", "group_by": "drug_class",
        "agg": "sum", "values": ["part_d", "part_b"],
    }).json()
    assert body["data"] == [
        {"group": "Diabetes", "part_d": 40.0, "part_b": 0.0},
        {"group": "Heart", "part_d": 15.0, "part_b": 3.0},
    ]

    one_column = client.get("/visual/chart", params={
        "table": "by_part", "chart_type": "compare_columns", "group_by": "drug_class",
        "agg": "sum", "values": ["part_d"]})
    assert one_column.status_code == 400
    text_column = client.get("/visual/chart", params={
        "table": "by_part", "chart_type": "compare_columns", "group_by": "drug_class",
        "agg": "sum", "values": ["part_d", "drug_class"]})
    assert text_column.status_code == 400
