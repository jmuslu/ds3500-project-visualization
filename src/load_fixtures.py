"""Load the Medicare files into SQLite and join them. Run: python -m src.load_fixtures"""
import logging
from pathlib import Path

import pandas as pd

from .database import get_connection
from .joins import build_joined_tables, verify_joined_tables
from .storage import DatasetStorage

logger = logging.getLogger(__name__)

RAW_FILES = {
    "part_d_spending": "medicare_part_d_2024.csv",
    "part_b_spending": "medicare_part_b_2024.csv",
    "part_d_geography": "medicare_part_d_geography_2024.csv",
    "drug_name_map": "drug_name_map.csv",
}


def load_fixtures(storage, fixtures_dir="fixtures"):
    """Store the raw tables and the name map, build the joined tables, and return the join report."""
    fixtures = Path(fixtures_dir)
    for table_name, filename in RAW_FILES.items():
        path = fixtures / filename
        if not path.is_file():
            logger.error("Missing file: %s", path)
            raise FileNotFoundError(f"Missing file: {path}")
        # Geography codes like "01" must stay text.
        df = pd.read_csv(path, dtype={"Prscrbr_Geo_Cd": str} if table_name == "part_d_geography" else None)
        storage.save(df, table_name)
        logger.info("Loaded %s: %s rows", table_name, len(df))

    connection = get_connection(storage.db_path)
    try:
        build_joined_tables(connection)
        return verify_joined_tables(connection)
    finally:
        connection.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(message)s")
    load_fixtures(DatasetStorage())
