import logging
import sqlite3

from .database import DB_PATH, TABLE_NAME_PATTERN, get_connection, initialize_database, list_tables

logger = logging.getLogger(__name__)


class DatasetStorage:
    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        initialize_database(self.db_path)

    def tables(self):
        """Return the names of all stored tables."""
        return list_tables(self.db_path)

    def save(self, df, table_name):
        """Replace the table called table_name with df in one transaction."""
        if not TABLE_NAME_PATTERN.match(table_name or ""):
            logger.error(f"Invalid table name: {table_name!r}")
            raise ValueError("Table name must start with a letter or underscore and use only letters, digits and underscores")

        connection = get_connection(self.db_path)
        try:
            # index=False keeps the table to exactly the dataset's columns.
            df.to_sql(table_name, connection, index=False, if_exists="replace")
            connection.commit()
            logger.debug(f"Stored table in SQLite: table={table_name}, rows={len(df)}")
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()
