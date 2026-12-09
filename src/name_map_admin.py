"""Logic behind the map review and data upload endpoints (no web code here)."""
import difflib
import io
import logging
from pathlib import Path

import pandas as pd

from data_pipeline.data_normalizer import (
    build_from_fixtures,
    load_overrides,
    normalize_drug_name,
    save_name_map,
    split_ingredients,
)

from .database import get_connection
from .load_fixtures import RAW_FILES, load_fixtures
from .storage import DatasetStorage

logger = logging.getLogger(__name__)

FIXTURES_DIR = Path("fixtures")  # tests point this at a temporary folder
OVERRIDE_FILE = "drug_name_overrides.csv"
MAP_FILE = "drug_name_map.csv"
WEAK_METHODS = ("prefix", "fuzzy", "unresolved")
MATCHED_METHODS = ("exact", "prefix", "fuzzy", "manual")
PROTECTED_TABLES = set(RAW_FILES) | {"all_drugs_joined", "spending_by_year"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_UNMATCHED_SHOWN = 500


def read_name_map(fixtures_dir=None):
    path = Path(fixtures_dir or FIXTURES_DIR) / MAP_FILE
    if not path.is_file():
        raise FileNotFoundError("Name map not built; run: python -m data_pipeline.data_normalizer")
    return pd.read_csv(path)


def _spending_by_key(db_path):
    """Total 2024 spending per canonical key, or an empty Series if the table is missing."""
    connection = get_connection(db_path)
    try:
        df = pd.read_sql_query("SELECT canonical_key, total_spending_2024 FROM all_drugs_joined", connection)
        return df.set_index("canonical_key")["total_spending_2024"]
    except Exception:  # table not loaded yet; review still works, just not sorted by spending
        return pd.Series(dtype=float)
    finally:
        connection.close()


def review_rows(db_path, limit=200, fixtures_dir=None):
    """Return the map rows worth a human look, biggest spending first."""
    name_map = read_name_map(fixtures_dir)
    weak = name_map[
        name_map["match_method"].isin(WEAK_METHODS) | name_map["atc_class_id"].isna()
    ].copy()
    spending = _spending_by_key(db_path)
    weak["spending_2024"] = weak["canonical_key"].map(spending).fillna(0.0)
    weak = weak.sort_values(["spending_2024", "raw_name"], ascending=[False, True]).head(limit)
    weak = weak[["raw_name", "source", "canonical_key", "match_method", "confidence",
                 "atc_class_name", "spending_2024"]]
    return weak.astype(object).where(weak.notna(), None).to_dict("records")


def clean_key(canonical_key):
    key = " + ".join(sorted(part for part in split_ingredients(canonical_key.replace("+", "/")) if part))
    if not key:
        raise ValueError("canonical_key must contain at least one ingredient")
    return key


def save_overrides(items, fixtures_dir=None):
    """Add or replace override rows (raw_name -> canonical_key). Returns how many were saved."""
    path = Path(fixtures_dir or FIXTURES_DIR) / OVERRIDE_FILE
    if path.is_file():
        existing = pd.read_csv(path)
    else:
        existing = pd.DataFrame(columns=["raw_name", "canonical_key"])

    rows = {" / ".join(split_ingredients(r.raw_name)): (r.raw_name, r.canonical_key)
            for r in existing.itertuples(index=False)}
    for raw_name, canonical_key in items:
        cleaned = " / ".join(split_ingredients(raw_name))
        if not cleaned:
            raise ValueError(f"Not a usable drug name: {raw_name!r}")
        rows[cleaned] = (raw_name.strip(), clean_key(canonical_key))

    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(list(rows.values()), columns=["raw_name", "canonical_key"]).to_csv(path, index=False)
    logger.info("Saved %d override(s) to %s", len(items), path)
    return len(items)


def rebuild(db_path, fixtures_dir=None):
    """Rebuild the name map from the fixtures plus overrides, then reload and re-join the tables."""
    fixtures = Path(fixtures_dir or FIXTURES_DIR)
    save_name_map(build_from_fixtures(fixtures), fixtures / MAP_FILE)
    report = load_fixtures(DatasetStorage(db_path), fixtures)
    logger.info("Rebuilt name map and joined tables")
    return report


def _vocabulary(name_map):
    return {item for row in name_map["ingredients"].dropna() for item in row.split("|")}


def store_upload(content, filename, table_name, drug_column, db_path, fixtures_dir=None):
    """Validate an uploaded CSV, attach drug keys, store it as a table, and return a report."""
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("File is larger than 50 MB")
    if table_name in PROTECTED_TABLES:
        raise ValueError(f"'{table_name}' is a built-in table; choose another name")
    try:
        df = pd.read_csv(io.BytesIO(content))
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as error:
        raise ValueError(f"Could not read {filename} as a CSV file") from error
    if df.empty:
        raise ValueError("The file has no rows")
    if drug_column not in df.columns:
        raise ValueError(f"Column '{drug_column}' not found. Columns: {', '.join(map(str, df.columns))}")

    fixtures = Path(fixtures_dir or FIXTURES_DIR)
    name_map = read_name_map(fixtures)
    vocabulary = _vocabulary(name_map)
    overrides = load_overrides(fixtures / OVERRIDE_FILE)
    class_of = (name_map.drop_duplicates("canonical_key")
                .set_index("canonical_key")["atc_class_name"].to_dict())

    results = {name: normalize_drug_name(name, vocabulary, overrides)
               for name in df[drug_column].dropna().unique()}
    df["canonical_key"] = df[drug_column].map(lambda n: results[n]["canonical_key"] if n in results else None)
    df["match_method"] = df[drug_column].map(lambda n: results[n]["match_method"] if n in results else None)
    df["atc_class_name"] = df["canonical_key"].map(class_of)

    DatasetStorage(db_path).save(df, table_name)

    counts = df[drug_column].value_counts()
    # Names on the most rows first: fixing those changes the most data.
    unmatched = sorted((n for n, r in results.items() if r["match_method"] not in MATCHED_METHODS),
                       key=lambda n: (-counts.get(n, 0), n))
    matched_count = len(results) - len(unmatched)
    shown = unmatched[:MAX_UNMATCHED_SHOWN]
    suggestions = {}
    for name in shown:
        close = difflib.get_close_matches(" / ".join(split_ingredients(name)), vocabulary, n=1, cutoff=0.7)
        if close:
            suggestions[name] = close[0]
    return {
        "table": table_name,
        "rows": len(df),
        "unique_names": len(results),
        "matched_names": matched_count,
        "unmatched_names": shown,
        "suggestions": suggestions,
        "unmatched_count": len(unmatched),
    }


def map_csv_bytes(fixtures_dir=None):
    """The full name map file, for download."""
    path = Path(fixtures_dir or FIXTURES_DIR) / MAP_FILE
    if not path.is_file():
        raise FileNotFoundError("Name map not built; run: python -m data_pipeline.data_normalizer")
    return path.read_bytes()


def import_map(content, fixtures_dir=None, apply=True):
    """Compare an edited copy of the map with the current one; save each changed key as an override.

    Only raw_name and canonical_key are read. Returns the list of changes
    (raw_name, old_key, new_key). With apply=False nothing is saved.
    """
    try:
        edited = pd.read_csv(io.BytesIO(content), dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as error:
        raise ValueError("Could not read the file as a CSV") from error
    missing = {"raw_name", "canonical_key"} - set(edited.columns)
    if missing:
        raise ValueError(f"The file is missing column(s): {', '.join(sorted(missing))}")

    current = read_name_map(fixtures_dir)
    current_keys = {(r.source, r.raw_name): r.canonical_key for r in current.itertuples(index=False)}
    has_source = "source" in edited.columns

    changes = {}  # cleaned raw name -> (raw_name, old_key, new_key)
    for row in edited.dropna(subset=["raw_name", "canonical_key"]).itertuples(index=False):
        new_key = row.canonical_key.strip()
        if not new_key:
            continue
        candidates = ([(row.source, row.raw_name)] if has_source
                      else [(src, row.raw_name) for src in current["source"].unique()])
        old_key = next((current_keys[c] for c in candidates if c in current_keys), None)
        if old_key is None:
            continue  # not a name in the map; ignore rather than invent one
        new_key = clean_key(new_key)
        if new_key == old_key:
            continue
        cleaned = " / ".join(split_ingredients(row.raw_name))
        if cleaned in changes and changes[cleaned][2] != new_key:
            raise ValueError(f"'{row.raw_name}' is given two different keys in the file")
        changes[cleaned] = (row.raw_name, old_key, new_key)

    result = list(changes.values())
    if apply and result:
        save_overrides([(raw, new) for raw, _, new in result], fixtures_dir)
    return result
