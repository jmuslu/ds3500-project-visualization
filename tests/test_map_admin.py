import sqlite3

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import main
from src import name_map_admin as admin
from src.visualization import cache as cache_module
from src.visualization import routes as visual_routes
from src.visualization.cache import VisualCache

MAP = pd.DataFrame({
    "raw_name": ["Apixaban", "Apixaban*", "Metformin", "Zzzdrug"],
    "source": ["part_d"] * 4,
    "canonical_key": ["apixaban", "apixaban", "metformin", "zzzdrug"],
    "ingredients": ["apixaban", "apixaban", "metformin", "zzzdrug"],
    "match_method": ["exact", "exact", "fuzzy", "unresolved"],
    "confidence": [1.0, 1.0, 0.9, 0.0],
    "atc_class_id": ["B01", "B01", None, None],
    "atc_class_name": ["Anticoagulants", "Anticoagulants", None, None],
})


@pytest.fixture
def env(tmp_path, monkeypatch):
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    MAP.to_csv(fixtures / "drug_name_map.csv", index=False)
    db_path = tmp_path / "t.db"
    with sqlite3.connect(db_path) as connection:
        pd.DataFrame({"canonical_key": ["metformin", "zzzdrug"],
                      "total_spending_2024": [5.0, 99.0]}).to_sql("all_drugs_joined", connection, index=False)
    monkeypatch.setattr(admin, "FIXTURES_DIR", fixtures)
    monkeypatch.setattr(visual_routes, "DB_PATH", str(db_path))
    monkeypatch.setattr(cache_module, "visual_cache", VisualCache())
    with TestClient(main.app) as client:
        yield client, fixtures, db_path


def test_review_lists_weak_rows_biggest_spending_first(env):
    client, _, _ = env
    rows = client.get("/map/review").json()
    assert [r["raw_name"] for r in rows] == ["Zzzdrug", "Metformin"]


def test_override_saves_and_replaces(env):
    client, fixtures, _ = env
    body = {"overrides": [{"raw_name": "Zzzdrug", "canonical_key": "Real Drug"}], "rebuild": False}
    assert client.post("/map/override", json=body).json() == {"saved": 1, "rebuilt": False}
    body["overrides"][0]["canonical_key"] = "other"
    client.post("/map/override", json=body)
    saved = pd.read_csv(fixtures / "drug_name_overrides.csv")
    assert saved.to_dict("records") == [{"raw_name": "Zzzdrug", "canonical_key": "other"}]


def test_override_rejects_empty_key(env):
    client, _, _ = env
    body = {"overrides": [{"raw_name": "Zzzdrug", "canonical_key": "  "}], "rebuild": False}
    assert client.post("/map/override", json=body).status_code == 422


def test_override_rebuilds_when_asked(env, monkeypatch):
    client, _, _ = env
    calls = []
    monkeypatch.setattr(admin, "rebuild", lambda db_path: calls.append(db_path))
    body = {"overrides": [{"raw_name": "Zzzdrug", "canonical_key": "x"}]}
    assert client.post("/map/override", json=body).json()["rebuilt"] is True
    assert len(calls) == 1


def upload(client, csv, table="mine", column="drug"):
    return client.post("/datasets/upload", files={"file": ("f.csv", csv, "text/csv")},
                       data={"table_name": table, "drug_column": column})


def test_upload_matches_names_and_stores_table(env):
    client, _, db_path = env
    response = upload(client, "drug,cost\nApixaban,5\nMetformin,2\nNopeDrug,1\n")
    report = response.json()
    assert response.status_code == 200
    assert report["unique_names"] == 3 and report["matched_names"] == 2
    assert report["unmatched_names"] == ["NopeDrug"]
    stored = pd.read_sql_query("SELECT * FROM mine", sqlite3.connect(db_path))
    assert stored.loc[stored["drug"] == "Apixaban", "atc_class_name"].iloc[0] == "Anticoagulants"
    assert "mine" in client.get("/visual/tables").json()


@pytest.mark.parametrize("csv,table,column,status", [
    ("drug,cost\nA,1\n", "all_drugs_joined", "drug", 422),   # built-in table
    ("drug,cost\nA,1\n", "bad name", "drug", 422),            # invalid name
    ("drug,cost\nA,1\n", "ok", "missing", 422),               # no such column
    ("", "ok", "drug", 422),                                  # empty file
])
def test_upload_rejects_bad_input(env, csv, table, column, status):
    client, _, _ = env
    assert upload(client, csv, table, column).status_code == status


def test_upload_suggests_close_matches_and_orders_by_rows(env):
    client, _, _ = env
    report = upload(client, "drug,cost\nApixabin,1\nApixabin,1\nQqqqq,1\nMetformn,1\n").json()
    assert report["unmatched_names"][0] == "Apixabin"          # on the most rows
    assert report["suggestions"]["Apixabin"] == "apixaban"
    assert "Qqqqq" not in report["suggestions"]


def test_saved_override_applies_on_next_upload(env):
    client, _, _ = env
    csv = "drug,cost\nNopeDrug,1\n"
    assert upload(client, csv).json()["matched_names"] == 0
    body = {"overrides": [{"raw_name": "NopeDrug", "canonical_key": "apixaban"}], "rebuild": False}
    client.post("/map/override", json=body)
    report = upload(client, csv).json()
    assert report["matched_names"] == 1 and report["unmatched_count"] == 0


def test_download_returns_the_map_file(env):
    client, _, _ = env
    response = client.get("/map/download")
    assert response.status_code == 200
    assert response.text.startswith("raw_name,source,canonical_key")


def edited_map(**changes):
    df = MAP.copy()
    for raw_name, key in changes.items():
        df.loc[df["raw_name"] == raw_name, "canonical_key"] = key
    return df.to_csv(index=False)


def import_map(client, csv, dry_run):
    return client.post("/map/import", files={"file": ("m.csv", csv, "text/csv")},
                       data={"dry_run": str(dry_run).lower()})


def test_import_dry_run_lists_changes_without_saving(env):
    client, fixtures, _ = env
    report = import_map(client, edited_map(Zzzdrug="realdrug"), True).json()
    assert report["changed"] == 1
    assert report["changes"][0] == {"raw_name": "Zzzdrug", "old_key": "zzzdrug", "new_key": "realdrug"}
    assert not (fixtures / "drug_name_overrides.csv").exists()


def test_import_saves_only_changed_rows_and_rebuilds(env, monkeypatch):
    client, fixtures, _ = env
    calls = []
    monkeypatch.setattr(admin, "rebuild", lambda db_path: calls.append(db_path))
    assert import_map(client, edited_map(Zzzdrug="realdrug"), False).json()["changed"] == 1
    saved = pd.read_csv(fixtures / "drug_name_overrides.csv")
    assert saved.to_dict("records") == [{"raw_name": "Zzzdrug", "canonical_key": "realdrug"}]
    assert len(calls) == 1


def test_import_unchanged_file_changes_nothing(env):
    client, _, _ = env
    assert import_map(client, MAP.to_csv(index=False), False).json()["changed"] == 0


def test_import_rejects_file_without_key_column(env):
    client, _, _ = env
    assert import_map(client, "name,other\na,b\n", True).status_code == 422
