"""API endpoints for reviewing/fixing the drug name map and uploading datasets."""
import logging

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from . import name_map_admin as admin
from .database import TABLE_NAME_PATTERN
from .visualization import cache as cache_module
from .visualization import routes as visual_routes

logger = logging.getLogger(__name__)
router = APIRouter(tags=["map and uploads"])


class OverrideItem(BaseModel):
    raw_name: str = Field(min_length=1)
    canonical_key: str = Field(min_length=1)


class OverrideRequest(BaseModel):
    overrides: list[OverrideItem] = Field(min_length=1)
    rebuild: bool = True  # rebuild right away so charts reflect the fix


def _db_path():
    return visual_routes.DB_PATH  # one place decides which database is used


def _clear_cache():
    cache_module.visual_cache.client.flushall()


@router.get("/map/review")
def map_review(limit: int = Query(200, ge=1, le=2000)):
    """Drug names the map is unsure about, biggest spending first."""
    try:
        return admin.review_rows(_db_path(), limit)
    except FileNotFoundError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/map/override")
def map_override(request: OverrideRequest):
    """Save manual fixes (raw name -> drug key) and, by default, rebuild the map and joins."""
    items = [(item.raw_name, item.canonical_key) for item in request.overrides]
    try:
        saved = admin.save_overrides(items)
        if request.rebuild:
            admin.rebuild(_db_path())
            _clear_cache()
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"saved": saved, "rebuilt": request.rebuild}


@router.post("/map/rebuild")
def map_rebuild():
    """Rebuild the name map and joined tables from the fixture files and overrides."""
    try:
        admin.rebuild(_db_path())
    except FileNotFoundError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    _clear_cache()
    return {"rebuilt": True}


@router.post("/datasets/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    table_name: str = Form(...),
    drug_column: str = Form(...),
):
    """Store a CSV as a new table, adding canonical_key, match_method and atc_class_name columns."""
    if not TABLE_NAME_PATTERN.match(table_name):
        raise HTTPException(status_code=422, detail="Table name must start with a letter or underscore "
                            "and use only letters, digits and underscores")
    content = await file.read(admin.MAX_UPLOAD_BYTES + 1)
    try:
        report = admin.store_upload(content, file.filename, table_name, drug_column, _db_path())
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    _clear_cache()
    logger.info("Uploaded %s as %s (%d rows)", file.filename, table_name, report["rows"])
    return report
