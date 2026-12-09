import logging
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query

from data_pipeline import normalize_drug_name
from src import HealthResponse, log_requests, setup_logging
from src.map_routes import router as map_router
from src.visualization.routes import router as visual_router

setup_logging(verbose=True)
logger = logging.getLogger(__name__)

app = FastAPI(title="Medicare Drug Spending API", version="1.0.0")
app.middleware("http")(log_requests)  # run log_requests around EVERY request
app.include_router(visual_router)
app.include_router(map_router)


@app.get("/health", response_model=HealthResponse)
def health_check():
    """Return the application status and version."""
    return {"status": "ok", "version": "1.0.0"}


# ---- Drug name normalization (reads the prebuilt fixtures/drug_name_map.csv) ----
FIXTURES = Path("fixtures")


def load_name_map():
    """Return the name map DataFrame, or raise 503 if it has not been built."""
    path = FIXTURES / "drug_name_map.csv"
    if not path.is_file():
        logger.error("Name map not found: %s", path)
        raise HTTPException(
            status_code=503,
            detail="Name map not built; run: python -m data_pipeline.data_normalizer",
        )
    return pd.read_csv(path)


@app.get("/normalize", response_model=dict)
def normalize_name(name: str = Query(min_length=1)):
    """Return the canonical key, ingredients, ATC class and match method for a generic name."""
    name_map = load_name_map()
    lookup = name_map.assign(_raw=name_map["raw_name"].str.lower().str.strip())
    hits = lookup[lookup["_raw"] == name.lower().strip()]

    if not hits.empty:
        row = hits.iloc[0]
        result = {
            "canonical_key": row["canonical_key"],
            "ingredients": str(row["ingredients"]).split("|"),
            "match_method": row["match_method"],
            "confidence": float(row["confidence"]),
            "atc_class_id": None if pd.isna(row["atc_class_id"]) else row["atc_class_id"],
            "atc_class_name": None if pd.isna(row["atc_class_name"]) else row["atc_class_name"],
            "in_map": True,
        }
    else:
        vocabulary = {item for row in name_map["ingredients"].dropna() for item in row.split("|")}
        result = normalize_drug_name(name, vocabulary)
        result.update({"atc_class_id": None, "atc_class_name": None, "in_map": False})
    result["raw_name"] = name
    logger.info("Normalized name: %s -> %s (%s)", name, result["canonical_key"], result["match_method"])
    return result
