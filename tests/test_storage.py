import sqlite3

import pandas as pd
import pytest


def test_save_creates_a_table_with_numeric_columns(test_storage):
    test_storage.save(pd.DataFrame({"name": ["a", "b"], "spending": [1.5, 2.5], "claims": [1, 2]}), "sample")

    assert test_storage.tables() == ["sample"]
    with sqlite3.connect(test_storage.db_path) as connection:
        types = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(sample)")}
    # the chart page decides what is numeric from these declared types
    assert types == {"name": "TEXT", "spending": "REAL", "claims": "INTEGER"}


def test_save_replaces_a_table_with_the_same_name(test_storage):
    test_storage.save(pd.DataFrame({"x": [1, 2, 3]}), "sample")
    test_storage.save(pd.DataFrame({"y": [9]}), "sample")

    with sqlite3.connect(test_storage.db_path) as connection:
        assert connection.execute("SELECT * FROM sample").fetchall() == [(9,)]


@pytest.mark.parametrize("name", ["bad name", "x; DROP TABLE y", "1table", 'a"b', ""])
def test_save_rejects_unsafe_table_names(test_storage, name):
    with pytest.raises(ValueError):
        test_storage.save(pd.DataFrame({"x": [1]}), name)
    assert test_storage.tables() == []
