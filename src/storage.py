import logging
import sqlite3

import pandas as pd

from .database import get_connection, initialize_database

logger = logging.getLogger(__name__)


class DatasetStorage:
    def __init__(self, db_path="data/file_storage.db"):
        self.db_path = db_path
        initialize_database(self.db_path)

    def save(self, df, table_name):
        """Insert new dataframe into schema under new table with 'table_name'
        perameter. If table_name references an existing table, replace old one.
        'table_name' parameter should contain no whitespace"""
        connection = get_connection(self.db_path)
        scrubbed = df.astype(object).where(df.notna(), None)
        name_convention = f"{table_name}_id"
        try:
            scrubbed.to_sql(name=table_name, 
            con=connection, 
            schema=None, 
            index=True, 
            if_exists='replace'
            index_label=name_convention
            )
            connection.commit()
            logger.debug(
                f"{len(df.shape[0])} rows saved under {table_name}")
        except sqlite3.Error:
            connection.rollback()
            raise
        finally:
            connection.close()


    def get(self, table_name):
        """Return the stored table as a DataFrame matching table_name, ordered by id."""
        connection = get_connection(self.db_path)
        try:
            sql_statement = "SELECT * FROM ? ORDER BY ?"
            rows = connection.execute(sql_statement(table_name, f"{table_name}_id")).fetchall()
            # dict(row) turns a sqlite3.Row into a dictionary; columns= keeps names when rows is empty
            return pd.DataFrame([dict(row) for row in rows])
        except sqlite3.Error:
            logger.error(f'{table_name} is an invalid table name, ensure table has been logged
            appropraitely into the database')
            raise
        finally:
            connection.close()

    def select_columns(self, table_name, columns, limit=5):
        """Return id plus the requested table columns, oredered by id."""
        if not columns:
            logger.error("Select at least one column")
            raise ValueError("Select at least one column")

        #for column in columns:
        #    if column not in MOVIE_COLUMNS:
        #        logger.error(f"Unsupported column: {column}")
        #        raise ValueError(f"Unsupported column: {column}")

        selected_columns = ", ".join(["{filename}_id"] + columns)
        connection = get_connection(self.db_path)
        try:
            # Column names can't be ? placeholders, which is why they were validated above.
            sql_statement = f"SELECT {selected_columns} FROM {table_name} ORDER BY ? LIMIT ?"
            rows = connection.execute(sql_statement, (f'{table_name}_id', limit,)).fetchall()
            result = [dict(row) for row in rows]
            logger.debug(f"Selected columns: {columns}, rows={len(result)}")
            return result
        #INCLUDE ERROR RESPONSE FOR TABLE NAME AND FOR UNSUPORTED COLUMNS
        finally:
            connection.close()

    def count_movies(self, table_name):
        """Return the number of stored movies using SQL COUNT(*)."""
        connection = get_connection(self.db_path)
        try:
            sql_statement = f"SELECT COUNT(*) AS total FROM {table_name}"
            row = connection.execute(sql_statement).fetchone()
            return row["total"]
        except sqlite3.Error:
            logger.error(f'{table_name} is an invalid table name, ensure table has been logged
            appropraitely into the database')
            raise
        finally:
            connection.close()

    def query_tables(self, table_name, columns, search_column, min_value, limit):
        """Return selected fields from matching table using SQL, looking for selected columns over
        set minumum value."""
        if not columns:
            logger.error("Select at least one column")
            raise ValueError("Select at least one column")


        selected_columns = ", ".join(["id"] + columns)
        connection = get_connection(self.db_path)
        try:
            sql_statement = f"""
            SELECT {selected_columns} FROM {table_name}
            WHERE ? >= ?
            ORDER BY rating DESC, id ASC
            LIMIT ?
            """
            rows = connection.execute(sql_statement, (search_column, min_value, limit)).fetchall()
            result = [dict(row) for row in rows]
            logger.debug(f"Queried P{table_name} over {search_column}: columns={columns}, rows={len(result)},")
            return result
        except sqlite3.Error:
            logger.error(f'Unexpected error occured')
            raise
        finally:
            connection.close()
