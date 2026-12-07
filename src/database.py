import re
import sqlite3
from pathlib import Path

DB_PATH = "data/datasets.db"  # shared by the storage layer and the /visual router
TABLE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def get_connection(db_path):
    """Return a fresh connection with rows accessible by column name."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(db_path):
    """Create the database file and its folder if they do not exist."""
    connection = get_connection(db_path)
    connection.close()


def list_tables(db_path):
    """Return the names of all user tables in the database."""
    connection = get_connection(db_path)
    try:
        rows = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [row["name"] for row in rows]
    finally:
        connection.close()
