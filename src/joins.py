"""SQL joins: combine Part D, Part B and the geography file on the drug name map's key.

Every file is matched to drug_name_map on (source, raw name) and summed to one row per
canonical_key BEFORE the tables are joined, so a drug never appears twice.
"""
import logging

logger = logging.getLogger(__name__)

YEARS = range(2020, 2025)
REQUIRED_TABLES = ["drug_name_map", "part_d_spending", "part_b_spending", "part_d_geography"]
TOLERANCE = 1e-6  # relative difference allowed between a joined total and its source total

# One row per drug class and key, so joining the class on never repeats a drug.
CLASS_BY_KEY = """
cls AS (
    SELECT canonical_key, MAX(atc_class_id) AS class_id, MAX(atc_class_name) AS class_name
    FROM drug_name_map GROUP BY canonical_key
)"""

# Column types are declared on purpose: the Visualize page decides what is numeric from them.
JOINED_TABLE_SQL = """
CREATE TABLE all_drugs_joined (
    atc_class_name TEXT,
    canonical_key TEXT,
    total_spending_2024 REAL,
    partd_spending_2024 REAL,
    partd_claims_2024 REAL,
    partd_benes_2024 REAL,
    partb_spending_2024 REAL,
    partb_claims_2024 REAL,
    partb_benes_2024 REAL,
    geo_claims REAL,
    geo_drug_cost REAL,
    geo_prescribers REAL,
    in_part_d INTEGER,
    in_part_b INTEGER,
    in_geography INTEGER,
    atc_class_id TEXT
)"""

JOINED_INSERT_SQL = f"""
WITH
d AS (
    SELECT m.canonical_key AS canonical_key,
           SUM(p.Tot_Spndng_2024) AS spending, SUM(p.Tot_Clms_2024) AS claims, SUM(p.Tot_Benes_2024) AS benes
    FROM part_d_spending p
    JOIN drug_name_map m ON m.source = 'part_d' AND m.raw_name = p.Gnrc_Name
    WHERE p.Mftr_Name = 'Overall'
    GROUP BY m.canonical_key
),
b AS (
    SELECT m.canonical_key AS canonical_key,
           SUM(p.Tot_Spndng_2024) AS spending, SUM(p.Tot_Clms_2024) AS claims, SUM(p.Tot_Benes_2024) AS benes
    FROM part_b_spending p
    JOIN drug_name_map m ON m.source = 'part_b' AND m.raw_name = p.Gnrc_Name
    GROUP BY m.canonical_key
),
g AS (
    SELECT m.canonical_key AS canonical_key,
           SUM(p.Tot_Clms) AS claims, SUM(p.Tot_Drug_Cst) AS cost, SUM(p.Tot_Prscrbrs) AS prescribers
    FROM part_d_geography p
    JOIN drug_name_map m ON m.source = 'geography' AND m.raw_name = p.Gnrc_Name
    WHERE p.Prscrbr_Geo_Lvl = 'National'
    GROUP BY m.canonical_key
),
keys AS (
    SELECT canonical_key FROM d UNION SELECT canonical_key FROM b UNION SELECT canonical_key FROM g
),
{CLASS_BY_KEY}
INSERT INTO all_drugs_joined
SELECT COALESCE(cls.class_name, 'Unclassified'),
       k.canonical_key,
       COALESCE(d.spending, 0) + COALESCE(b.spending, 0),
       d.spending, d.claims, d.benes,
       b.spending, b.claims, b.benes,
       g.claims, g.cost, g.prescribers,
       d.canonical_key IS NOT NULL,
       b.canonical_key IS NOT NULL,
       g.canonical_key IS NOT NULL,
       cls.class_id
FROM keys k
LEFT JOIN d ON d.canonical_key = k.canonical_key
LEFT JOIN b ON b.canonical_key = k.canonical_key
LEFT JOIN g ON g.canonical_key = k.canonical_key
LEFT JOIN cls ON cls.canonical_key = k.canonical_key
ORDER BY k.canonical_key
"""

BY_YEAR_TABLE_SQL = """
CREATE TABLE spending_by_year (
    atc_class_name TEXT,
    canonical_key TEXT,
    Brnd_Name TEXT,
    Gnrc_Name TEXT,
    Year INTEGER,
    spending REAL,
    claims REAL,
    beneficiaries REAL
)"""


def _by_year_insert_sql():
    """One select per year, stacked with UNION ALL: the raw file has one column per year."""
    selects = [
        f"""
    SELECT COALESCE(cls.class_name, 'Unclassified'), m.canonical_key, p.Brnd_Name, p.Gnrc_Name,
           {year}, p.Tot_Spndng_{year}, p.Tot_Clms_{year}, p.Tot_Benes_{year}
    FROM part_d_spending p
    JOIN drug_name_map m ON m.source = 'part_d' AND m.raw_name = p.Gnrc_Name
    LEFT JOIN cls ON cls.canonical_key = m.canonical_key
    WHERE p.Mftr_Name = 'Overall' AND p.Tot_Spndng_{year} IS NOT NULL"""
        for year in YEARS
    ]
    return f"WITH {CLASS_BY_KEY}\nINSERT INTO spending_by_year" + "\nUNION ALL".join(selects)


def build_joined_tables(connection):
    """Create all_drugs_joined and spending_by_year from the raw tables, replacing old ones."""
    missing = [table for table in REQUIRED_TABLES if not _has_table(connection, table)]
    if missing:
        logger.error("Cannot join, missing tables: %s", missing)
        raise ValueError(f"Cannot join, missing tables: {missing}")

    for table, create_sql, insert_sql in [
        ("all_drugs_joined", JOINED_TABLE_SQL, JOINED_INSERT_SQL),
        ("spending_by_year", BY_YEAR_TABLE_SQL, _by_year_insert_sql()),
    ]:
        connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute(create_sql)
        connection.execute(insert_sql)
    connection.commit()
    logger.debug("Built all_drugs_joined and spending_by_year")


def _has_table(connection, table):
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def _scalar(connection, sql):
    return connection.execute(sql).fetchone()[0]


def _check_total(name, joined, source):
    """Raise if a joined total does not equal the total of the rows it came from."""
    joined, source = joined or 0.0, source or 0.0
    if abs(joined - source) > TOLERANCE * max(1.0, abs(source)):
        logger.error("Join changed the %s total: joined=%s source=%s", name, joined, source)
        raise ValueError(f"Join changed the {name} total: joined={joined}, source={source}")


def verify_joined_tables(connection):
    """Check the joined tables against their sources and return a report dictionary.

    Raises ValueError if a key repeats or any total changed, which is what a duplicated
    name-map row (a fan-out) would cause.
    """
    rows = _scalar(connection, "SELECT COUNT(*) FROM all_drugs_joined")
    keys = _scalar(connection, "SELECT COUNT(DISTINCT canonical_key) FROM all_drugs_joined")
    if rows != keys:
        logger.error("canonical_key is not unique: %s rows, %s keys", rows, keys)
        raise ValueError(f"canonical_key is not unique: {rows} rows, {keys} keys")

    def mapped(table, source, where="1 = 1"):
        """Rows of a raw table whose generic name is in the map (EXISTS cannot fan out)."""
        return (
            f"FROM {table} p WHERE {where} AND EXISTS "
            f"(SELECT 1 FROM drug_name_map m WHERE m.source = '{source}' AND m.raw_name = p.Gnrc_Name)"
        )

    _check_total("Part D spending", _scalar(connection, "SELECT SUM(partd_spending_2024) FROM all_drugs_joined"),
                 _scalar(connection, "SELECT SUM(p.Tot_Spndng_2024) " + mapped("part_d_spending", "part_d", "p.Mftr_Name = 'Overall'")))
    _check_total("Part B spending", _scalar(connection, "SELECT SUM(partb_spending_2024) FROM all_drugs_joined"),
                 _scalar(connection, "SELECT SUM(p.Tot_Spndng_2024) " + mapped("part_b_spending", "part_b")))
    _check_total("geography drug cost", _scalar(connection, "SELECT SUM(geo_drug_cost) FROM all_drugs_joined"),
                 _scalar(connection, "SELECT SUM(p.Tot_Drug_Cst) " + mapped("part_d_geography", "geography", "p.Prscrbr_Geo_Lvl = 'National'")))
    year_columns = " + ".join(f"COALESCE(p.Tot_Spndng_{year}, 0)" for year in YEARS)
    _check_total("spending by year", _scalar(connection, "SELECT SUM(spending) FROM spending_by_year"),
                 _scalar(connection, f"SELECT SUM({year_columns}) " + mapped("part_d_spending", "part_d", "p.Mftr_Name = 'Overall'")))

    dropped = connection.execute(
        "SELECT COUNT(*), COALESCE(SUM(p.Tot_Spndng_2024), 0) FROM part_b_spending p WHERE NOT EXISTS "
        "(SELECT 1 FROM drug_name_map m WHERE m.source = 'part_b' AND m.raw_name = p.Gnrc_Name)"
    ).fetchone()
    part_b_total = _scalar(connection, "SELECT COALESCE(SUM(Tot_Spndng_2024), 0) FROM part_b_spending")
    report = {
        "drugs": rows,
        "in_all_three": _scalar(connection, "SELECT COUNT(*) FROM all_drugs_joined WHERE in_part_d AND in_part_b AND in_geography"),
        "in_part_d_and_part_b": _scalar(connection, "SELECT COUNT(*) FROM all_drugs_joined WHERE in_part_d AND in_part_b"),
        "part_b_only": _scalar(connection, "SELECT COUNT(*) FROM all_drugs_joined WHERE in_part_b AND NOT in_part_d"),
        "part_b_rows_dropped": dropped[0],
        "part_b_dollars_dropped": dropped[1],
        "part_b_share_dropped": dropped[1] / part_b_total if part_b_total else 0.0,
    }
    logger.info(
        "Join report: %s drugs; %s in Part D and Part B (%s in all three); %s Part B only; "
        "%s Part B rows without a drug name dropped (%.1f%% of Part B spending)",
        report["drugs"], report["in_part_d_and_part_b"], report["in_all_three"], report["part_b_only"],
        report["part_b_rows_dropped"], 100 * report["part_b_share_dropped"],
    )
    return report
