# data_normalizer.py
"""Normalize drug names so the Medicare datasets can be joined safely.

The CMS files spell the same drug differently ("Acetic Acid*", "Acebutolol HCl"
vs "Acebutolol Hcl", truncated names such as "Fluticasone/Umeclidin/Vilanter").
Every raw generic name is reduced to a canonical key made of its ingredients.
"""
import difflib
import logging
import re
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

# Words that describe the salt or form of a drug, not the drug itself.
SALT_WORDS = {
    "hcl", "hydrochloride", "sulfate", "sodium", "sod", "potassium", "mesylate",
    "maleate", "tartrate", "succinate", "succ", "acetate", "besylate", "phosphate",
    "phos", "phosp", "citrate", "fumarate", "fum", "bromide", "brm", "bromid",
    "propionate", "hydrobromide", "hbr", "tosylate", "nitrate", "oxide",
    "calcium", "disodium", "anhydrous", "hydrate", "monohydrate", "dihydrate",
    "pf", "preservative", "free", "er", "xr", "sr", "dr", "ir", "ext", "rel",
}
# Short CMS abbreviations that are expanded before matching.
ABBREVIATIONS = {
    "vit": "vitamin",
    "immun": "immune",
    "glob": "globulin",
    "vacc": "vaccine",
    "vac": "vaccine",
}

NOISE_PARTS = {"pf"}

MIN_PREFIX_LENGTH = 5
FUZZY_CUTOFF = 0.88

MAP_COLUMNS = [
    "raw_name", "source", "canonical_key", "ingredients", "match_method", "confidence",
]


def clean_ingredient(text):
    """Lowercase one ingredient and remove punctuation, dose numbers and salt words."""
    text = str(text).lower().replace("*", " ")
    tokens = re.findall(r"[a-z0-9]+", text)
    tokens = [ABBREVIATIONS.get(token, token) for token in tokens]
    # Salt words and dose numbers are only dropped when a real name word remains.
    kept = [t for t in tokens if t not in SALT_WORDS and not t.isdigit()]
    if not kept:
        kept = [t for t in tokens if not t.isdigit()] or tokens
    return " ".join(kept)


def split_ingredients(name):
    """Return the cleaned ingredient list for a raw generic name (split on '/')."""
    if pd.isna(name):
        return []
    parts = [clean_ingredient(part) for part in str(name).split("/")]
    parts = [part for part in parts if part]
    # A bare "PF" (preservative free) part is a note, not an ingredient.
    if len(parts) > 1:
        parts = [part for part in parts if part not in NOISE_PARTS] or parts
    return parts


def build_vocabulary(names, extra=()):
    """Return the set of cleaned single-ingredient names seen in the data."""
    vocabulary = set()
    for name in list(names) + list(extra):
        parts = split_ingredients(name)
        if len(parts) == 1:
            vocabulary.add(parts[0])
    return vocabulary


def resolve_ingredient(part, vocabulary):
    """Match one cleaned ingredient to the vocabulary.

    Returns (ingredient, method, confidence), where method is one of
    exact, prefix, fuzzy or unresolved.
    """
    if part in vocabulary:
        return part, "exact", 1.0

    # CMS truncates long names, so the part may be the start of a full name.
    if len(part) >= MIN_PREFIX_LENGTH:
        prefixed = sorted(word for word in vocabulary if word.startswith(part))
        if len(prefixed) == 1:
            return prefixed[0], "prefix", 0.9

    close = difflib.get_close_matches(part, vocabulary, n=1, cutoff=FUZZY_CUTOFF)
    if close:
        ratio = difflib.SequenceMatcher(None, part, close[0]).ratio()
        return close[0], "fuzzy", round(ratio, 2)

    return part, "unresolved", 0.0


def normalize_drug_name(name, vocabulary, overrides=None):
    """Normalize one raw generic name.

    overrides: optional dict of cleaned raw name -> canonical key, applied first.
    Returns a dict with canonical_key, ingredients (list), match_method, confidence.
    """
    parts = split_ingredients(name)
    if not parts:
        return {"canonical_key": "", "ingredients": [], "match_method": "unresolved", "confidence": 0.0}

    raw_clean = " / ".join(parts)
    if overrides and raw_clean in overrides:
        key = overrides[raw_clean]
        return {
            "canonical_key": key,
            "ingredients": key.split(" + "),
            "match_method": "manual",
            "confidence": 1.0,
        }

    resolved = [resolve_ingredient(part, vocabulary) for part in parts]
    ingredients = sorted({ingredient for ingredient, _, _ in resolved})
    methods = [method for _, method, _ in resolved]
    confidence = min(conf for _, _, conf in resolved)

    if "unresolved" in methods:
        method = "unresolved"
    elif "fuzzy" in methods:
        method = "fuzzy"
    elif "prefix" in methods:
        method = "prefix"
    else:
        method = "exact"

    return {
        "canonical_key": " + ".join(ingredients),
        "ingredients": ingredients,
        "match_method": method,
        "confidence": confidence,
    }


def load_overrides(filepath):
    """Load the manual override CSV (columns raw_name, canonical_key) as a dict."""
    path = Path(filepath)
    if not path.is_file():
        logger.warning("Override file not found: %s", path)
        return {}
    df = pd.read_csv(path)
    for column in ("raw_name", "canonical_key"):
        if column not in df.columns:
            logger.error("Override file is missing column: %s", column)
            raise ValueError(f"Override file is missing column: {column}")
    return {
        " / ".join(split_ingredients(row.raw_name)): str(row.canonical_key).strip().lower()
        for row in df.itertuples(index=False)
    }


def build_name_map(sources, overrides=None, extra_vocabulary=()):
    """Build the mapping table for every raw name in every source.

    sources: dict of source name -> iterable of raw generic names.
    Returns a DataFrame with the columns in MAP_COLUMNS, one row per
    (raw_name, source) pair.
    """
    if not sources:
        logger.error("No sources given")
        raise ValueError("No sources given")

    all_names = [name for names in sources.values() for name in names if pd.notna(name)]
    vocabulary = build_vocabulary(all_names, extra_vocabulary)

    rows = []
    for source, names in sources.items():
        for raw_name in sorted({name for name in names if pd.notna(name)}):
            result = normalize_drug_name(raw_name, vocabulary, overrides)
            rows.append({
                "raw_name": raw_name,
                "source": source,
                "canonical_key": result["canonical_key"],
                "ingredients": "|".join(result["ingredients"]),
                "match_method": result["match_method"],
                "confidence": result["confidence"],
            })

    name_map = pd.DataFrame(rows, columns=MAP_COLUMNS)
    logger.debug("Built name map: %d rows from %d sources", len(name_map), len(sources))
    return name_map


def name_map_to_dict(name_map):
    """Return {(source, raw_name): canonical_key} for fast lookups."""
    return {
        (row.source, row.raw_name): row.canonical_key
        for row in name_map.itertuples(index=False)
    }


def attach_atc(name_map, atc_lookup):
    """Add atc_class_id and atc_class_name to the name map.

    atc_lookup: DataFrame with Gnrc_Name, ATC_Class_Id, ATC_Class_Name. A drug
    can have several classes; the primary class is the first by class id.
    A combination drug takes the primary class of its first ingredient that has one.
    """
    atc = atc_lookup.copy()
    atc["key"] = atc["Gnrc_Name"].map(lambda name: " + ".join(sorted(split_ingredients(name))))
    primary = (
        atc.sort_values(["key", "ATC_Class_Id"])
        .drop_duplicates("key")
        .set_index("key")[["ATC_Class_Id", "ATC_Class_Name"]]
    )

    class_ids, class_names = [], []
    for ingredients in name_map["ingredients"]:
        found = None
        for ingredient in ingredients.split("|"):
            if ingredient in primary.index:
                found = primary.loc[ingredient]
                break
        class_ids.append(found["ATC_Class_Id"] if found is not None else None)
        class_names.append(found["ATC_Class_Name"] if found is not None else None)

    result = name_map.copy()
    result["atc_class_id"] = class_ids
    result["atc_class_name"] = class_names
    return result


def coverage_report(df, matched_column, weight_column=None):
    """Summarize how much of df is matched.

    matched_column: a boolean column that is True for matched rows.
    weight_column: optional numeric column (such as spending) for weighted coverage.
    """
    if matched_column not in df.columns:
        logger.error("Column not found: %s", matched_column)
        raise ValueError(f"Column not found: {matched_column}")

    matched = df[matched_column].astype(bool)
    report = {
        "rows": len(df),
        "rows_matched": int(matched.sum()),
        "row_coverage": round(float(matched.mean()), 4) if len(df) else 0.0,
    }
    if weight_column is not None:
        if weight_column not in df.columns:
            logger.error("Column not found: %s", weight_column)
            raise ValueError(f"Column not found: {weight_column}")
        weights = df[weight_column].fillna(0)
        total = float(weights.sum())
        report["weighted_coverage"] = round(float(weights[matched].sum()) / total, 4) if total else 0.0
    return report


def select_summary_rows(df, source):
    """Keep only the summary rows so totals are not double counted.

    source "part_d": rows where Mftr_Name is "Overall".
    source "geography": the National rows.
    source "part_b": every row (it has one row per HCPCS code).
    """
    if source == "part_d":
        return df[df["Mftr_Name"] == "Overall"]
    if source == "geography":
        return df[df["Prscrbr_Geo_Lvl"] == "National"]
    if source == "part_b":
        return df
    logger.error("Unsupported source: %s", source)
    raise ValueError(f"Unsupported source: {source}")


def checked_merge(left, right, on, how="left"):
    """Merge two DataFrames and raise if the join creates extra rows.

    A left join must return exactly as many rows as the left table. If it does
    not, the key is not unique on the right side (fan-out).
    """
    merged = left.merge(right, on=on, how=how)
    logger.debug("checked_merge: left=%d right=%d result=%d", len(left), len(right), len(merged))
    if how == "left" and len(merged) != len(left):
        logger.error("Join on %s fanned out: %d rows became %d", on, len(left), len(merged))
        raise ValueError(f"Join on {on} fanned out: {len(left)} rows became {len(merged)}")
    return merged


def save_name_map(name_map, filepath):
    """Save the mapping table as CSV and return the path."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    name_map.to_csv(path, index=False)
    logger.debug("Saved %d name map rows to %s", len(name_map), path)
    return path


def build_from_fixtures(fixtures_dir="fixtures"):
    """Build the full name map from the three Medicare files and the ATC lookup."""
    fixtures = Path(fixtures_dir)
    part_d = pd.read_csv(fixtures / "medicare_part_d_2024.csv", usecols=["Gnrc_Name"])
    part_b = pd.read_csv(fixtures / "medicare_part_b_2024.csv", usecols=["Gnrc_Name"])
    geography = pd.read_csv(fixtures / "medicare_part_d_geography_2024.csv", usecols=["Gnrc_Name"])
    atc = pd.read_csv(fixtures / "drug_atc_classes.csv")

    sources = {
        "part_d": part_d["Gnrc_Name"],
        "part_b": part_b["Gnrc_Name"],
        "geography": geography["Gnrc_Name"],
    }
    overrides = load_overrides(fixtures / "drug_name_overrides.csv")
    name_map = build_name_map(sources, overrides, extra_vocabulary=atc["Gnrc_Name"])
    return attach_atc(name_map, atc)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(message)s")
    result = build_from_fixtures()
    out = save_name_map(result, Path("fixtures") / "drug_name_map.csv")
    logger.info("Wrote %d rows to %s", len(result), out)
