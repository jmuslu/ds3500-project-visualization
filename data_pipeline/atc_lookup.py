# atc_lookup.py
"""Look up ATC drug classes for ingredient names using NLM's RxClass API.

Results are saved to fixtures/drug_atc_classes.csv so the network is only needed
when new ingredients are added, never at demo time.
"""
import json
import logging
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

logger = logging.getLogger(__name__)

RXCLASS_URL = "https://rxnav.nlm.nih.gov/REST/rxclass/class/byDrugName.json"
ATC_COLUMNS = ["Gnrc_Name", "ATC_Class_Id", "ATC_Class_Name"]


def fetch_atc_classes(name, timeout=30):
    """Return a sorted list of (class_id, class_name) ATC classes for one drug name.

    RxClass also returns classes of combination products that contain the drug.
    When the API reports a concept whose name equals the query, only that
    concept's classes are used; otherwise every returned class is used.
    """
    url = RXCLASS_URL + "?" + urllib.parse.urlencode({"drugName": name, "relaSource": "ATC"})
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                data = json.load(response)
            break
        except Exception as error:
            logger.debug("RxClass request failed for %s: %s", name, error)
    else:
        logger.warning("RxClass lookup failed for: %s", name)
        return None

    items = data.get("rxclassDrugInfoList", {}).get("rxclassDrugInfo", [])
    exact = [item for item in items if item["minConcept"]["name"].lower() == name.lower()]
    chosen = exact or items
    classes = {
        (item["rxclassMinConceptItem"]["classId"], item["rxclassMinConceptItem"]["className"])
        for item in chosen
    }
    return sorted(classes)


def extend_atc_lookup(atc_lookup, ingredients, fetch=fetch_atc_classes, workers=6):
    """Query ingredients that are not yet in the lookup and return the combined table.

    atc_lookup: DataFrame with the columns in ATC_COLUMNS.
    ingredients: iterable of cleaned ingredient names.
    fetch: function(name) -> list of (class_id, class_name) or None on failure.
    """
    known = set(atc_lookup["Gnrc_Name"].str.lower())
    todo = sorted({name for name in ingredients if name and name.lower() not in known})
    logger.info("Looking up %d new ingredients", len(todo))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(fetch, todo))

    rows = []
    for name, classes in zip(todo, results):
        for class_id, class_name in classes or []:
            rows.append({"Gnrc_Name": name, "ATC_Class_Id": class_id, "ATC_Class_Name": class_name})

    new_rows = pd.DataFrame(rows, columns=ATC_COLUMNS)
    logger.info("Added %d class rows for %d ingredients", len(new_rows), new_rows["Gnrc_Name"].nunique())
    return pd.concat([atc_lookup, new_rows], ignore_index=True)
