import sqlite3

import numpy as np
import pandas as pd
import pytest

from src import DatasetStorage
from src.database import get_connection
from src.joins import YEARS, build_joined_tables, verify_joined_tables
from src.load_fixtures import load_fixtures

MAP_COLUMNS = ["source", "raw_name", "canonical_key", "atc_class_id", "atc_class_name"]


def part_d_row(brand, generic, manufacturer, spending_2024, spending_2023=np.nan):
    row = {"Brnd_Name": brand, "Gnrc_Name": generic, "Mftr_Name": manufacturer}
    for year in YEARS:
        row[f"Tot_Spndng_{year}"] = np.nan
        row[f"Tot_Clms_{year}"] = np.nan
        row[f"Tot_Benes_{year}"] = np.nan
    row["Tot_Spndng_2024"], row["Tot_Clms_2024"], row["Tot_Benes_2024"] = spending_2024, 10.0, 5.0
    row["Tot_Spndng_2023"] = spending_2023
    return row


def make_tables():
    return {
        "drug_name_map": pd.DataFrame(
            [
                ("part_d", "Apixaban", "apixaban", "B01AF", "Factor Xa"),
                ("part_d", "Apixaban*", "apixaban", "B01AF", "Factor Xa"),  # a second spelling of one drug
                ("part_d", "Semaglutide", "semaglutide", None, None),
                ("part_b", "APIXABAN", "apixaban", "B01AF", "Factor Xa"),
                ("part_b", "Rituximab", "rituximab", None, None),
                ("geography", "Apixaban", "apixaban", "B01AF", "Factor Xa"),
                ("geography", "Semaglutide", "semaglutide", None, None),
            ],
            columns=MAP_COLUMNS,
        ),
        "part_d_spending": pd.DataFrame(
            [
                part_d_row("Eliquis", "Apixaban", "Overall", 100.0, spending_2023=80.0),
                part_d_row("Eliquis", "Apixaban", "Pfizer", 100.0),  # manufacturer row: must not be counted
                part_d_row("Apixaban Generic", "Apixaban*", "Overall", 50.0),
                part_d_row("Ozempic", "Semaglutide", "Overall", 30.0),
            ]
        ),
        "part_b_spending": pd.DataFrame(
            {
                "HCPCS_Cd": ["A1", "A2", "B1", "C1"],
                "Gnrc_Name": ["APIXABAN", "APIXABAN", "Rituximab", None],  # last row has no drug name
                "Tot_Spndng_2024": [10.0, 5.0, 40.0, 7.0],
                "Tot_Clms_2024": [1.0, 1.0, 1.0, 1.0],
                "Tot_Benes_2024": [1.0, 1.0, 1.0, 1.0],
            }
        ),
        "part_d_geography": pd.DataFrame(
            {
                "Prscrbr_Geo_Lvl": ["National", "State", "National"],
                "Gnrc_Name": ["Apixaban", "Apixaban", "Semaglutide"],
                "Tot_Prscrbrs": [9.0, 1.0, 4.0],
                "Tot_Clms": [20.0, 2.0, 8.0],
                "Tot_Drug_Cst": [140.0, 5.0, 29.0],
            }
        ),
    }


@pytest.fixture
def small_db(test_storage):
    for name, df in make_tables().items():
        test_storage.save(df, name)
    connection = get_connection(test_storage.db_path)
    build_joined_tables(connection)
    yield connection
    connection.close()


def joined(connection):
    rows = connection.execute("SELECT * FROM all_drugs_joined").fetchall()
    return {row["canonical_key"]: dict(row) for row in rows}


def test_one_row_per_drug_and_spellings_collapse(small_db):
    drugs = joined(small_db)
    assert sorted(drugs) == ["apixaban", "rituximab", "semaglutide"]
    assert drugs["apixaban"]["partd_spending_2024"] == 150.0  # 100 + 50; the Pfizer row is not added


def test_each_source_is_summed_and_flagged(small_db):
    drugs = joined(small_db)
    apixaban = drugs["apixaban"]
    assert apixaban["partb_spending_2024"] == 15.0
    assert apixaban["geo_drug_cost"] == 140.0  # National row only
    assert apixaban["total_spending_2024"] == 165.0
    assert (apixaban["in_part_d"], apixaban["in_part_b"], apixaban["in_geography"]) == (1, 1, 1)
    assert apixaban["atc_class_name"] == "Factor Xa"


def test_drug_missing_from_a_source_is_blank_not_zero(small_db):
    drugs = joined(small_db)
    assert drugs["semaglutide"]["partb_spending_2024"] is None
    assert drugs["semaglutide"]["in_part_b"] == 0
    assert drugs["rituximab"]["partd_spending_2024"] is None
    assert drugs["rituximab"]["in_part_d"] == 0
    assert drugs["rituximab"]["total_spending_2024"] == 40.0  # a missing source counts as 0 in the total
    assert drugs["rituximab"]["atc_class_name"] == "Unclassified"


def test_part_b_rows_without_a_drug_name_are_dropped_and_reported(small_db):
    report = verify_joined_tables(small_db)
    assert report["part_b_rows_dropped"] == 1
    assert report["part_b_dollars_dropped"] == 7.0
    assert report["drugs"] == 3 and report["in_part_d_and_part_b"] == 1 and report["part_b_only"] == 1
    total = small_db.execute("SELECT SUM(partb_spending_2024) FROM all_drugs_joined").fetchone()[0]
    assert total == 55.0  # 62 in the file minus the 7 dropped


def test_column_types_are_declared_so_the_charts_see_numbers(small_db):
    types = {row["name"]: row["type"] for row in small_db.execute("PRAGMA table_info(all_drugs_joined)")}
    for column, declared in types.items():
        expected = "TEXT" if column in ("atc_class_name", "canonical_key", "atc_class_id") else None
        if expected:
            assert declared == expected, column
        else:
            assert declared in ("REAL", "INTEGER"), column
    by_year = {row["name"]: row["type"] for row in small_db.execute("PRAGMA table_info(spending_by_year)")}
    assert by_year["Year"] == "INTEGER" and by_year["spending"] == "REAL"


def test_first_columns_give_a_useful_default_chart(small_db):
    columns = [row["name"] for row in small_db.execute("PRAGMA table_info(all_drugs_joined)")]
    assert columns[:3] == ["atc_class_name", "canonical_key", "total_spending_2024"]


def test_spending_by_year_has_one_row_per_brand_per_year_with_data(small_db):
    rows = small_db.execute("SELECT Brnd_Name, Year, spending FROM spending_by_year ORDER BY Brnd_Name, Year").fetchall()
    assert [(r["Brnd_Name"], r["Year"], r["spending"]) for r in rows] == [
        ("Apixaban Generic", 2024, 50.0),
        ("Eliquis", 2023, 80.0),
        ("Eliquis", 2024, 100.0),
        ("Ozempic", 2024, 30.0),
    ]
    assert small_db.execute("SELECT typeof(Year) FROM spending_by_year LIMIT 1").fetchone()[0] == "integer"


def test_a_duplicated_map_row_is_caught_instead_of_inflating_totals(test_storage):
    tables = make_tables()
    tables["drug_name_map"] = pd.concat([tables["drug_name_map"], tables["drug_name_map"].iloc[[0]]], ignore_index=True)
    for name, df in tables.items():
        test_storage.save(df, name)
    connection = get_connection(test_storage.db_path)
    try:
        build_joined_tables(connection)
        with pytest.raises(ValueError):
            verify_joined_tables(connection)
    finally:
        connection.close()


def test_missing_tables_are_reported(test_storage):
    test_storage.save(make_tables()["drug_name_map"], "drug_name_map")
    connection = get_connection(test_storage.db_path)
    try:
        with pytest.raises(ValueError):
            build_joined_tables(connection)
    finally:
        connection.close()


def test_rebuilding_replaces_the_tables(small_db):
    build_joined_tables(small_db)
    assert small_db.execute("SELECT COUNT(*) FROM all_drugs_joined").fetchone()[0] == 3


# ---- the real Medicare files ----

@pytest.fixture(scope="module")
def real_db(tmp_path_factory):
    storage = DatasetStorage(tmp_path_factory.mktemp("real") / "real.db")
    report = load_fixtures(storage, "fixtures")
    return storage, report


def test_real_totals_match_the_source_files(real_db):
    storage, report = real_db
    part_d = pd.read_csv("fixtures/medicare_part_d_2024.csv", usecols=["Mftr_Name", "Tot_Spndng_2024"])
    part_b = pd.read_csv("fixtures/medicare_part_b_2024.csv", usecols=["Gnrc_Name", "Tot_Spndng_2024"])
    geography = pd.read_csv("fixtures/medicare_part_d_geography_2024.csv", usecols=["Prscrbr_Geo_Lvl", "Tot_Drug_Cst"])

    with sqlite3.connect(storage.db_path) as connection:
        def total(column):
            return connection.execute(f"SELECT SUM({column}) FROM all_drugs_joined").fetchone()[0]

        assert total("partd_spending_2024") == pytest.approx(part_d[part_d["Mftr_Name"] == "Overall"]["Tot_Spndng_2024"].sum())
        assert total("partb_spending_2024") == pytest.approx(part_b.dropna(subset=["Gnrc_Name"])["Tot_Spndng_2024"].sum())
        assert total("geo_drug_cost") == pytest.approx(geography[geography["Prscrbr_Geo_Lvl"] == "National"]["Tot_Drug_Cst"].sum())
        rows, keys = connection.execute("SELECT COUNT(*), COUNT(DISTINCT canonical_key) FROM all_drugs_joined").fetchone()
    assert rows == keys == report["drugs"]


def test_real_join_finds_the_drugs_that_raw_names_miss(real_db):
    _, report = real_db
    assert report["in_part_d_and_part_b"] == 440  # joining on raw lowercase names finds only 300
    assert report["part_b_rows_dropped"] == 74
    assert 0.10 < report["part_b_share_dropped"] < 0.15


def test_real_joined_table_has_the_expected_drugs(real_db):
    storage, _ = real_db
    assert {"all_drugs_joined", "spending_by_year"} <= set(storage.tables())
    with sqlite3.connect(storage.db_path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM all_drugs_joined").fetchone()[0]
        big = connection.execute(
            "SELECT canonical_key FROM all_drugs_joined WHERE total_spending_2024 > 1e10"
        ).fetchall()
    assert count > 2000
    assert "apixaban" in {row[0] for row in big}
