# Medicare Drug Spending Explorer

Pick a table, click a chart type, and see what Medicare spends on prescription drugs (2020-2024). Three files from CMS (Part D, Part B and state-level prescribing) spell drug names differently; this project gives each drug one key so the files can be joined and charted together.

## Start it

Setup (once), then start. Run these in a terminal inside the project folder (PowerShell shown; on macOS/Linux use `venv/bin/python`).

```powershell
python -m venv venv
.\venv\Scripts\python -m pip install -r requirements.txt
.\venv\Scripts\python run_app.py
```

The first start loads the data (under a minute), then your browser opens the app at http://localhost:8501. The menu on the left has three pages: **Charts** (explore the data), **Upload data** (add your own CSV, see feature 3) and **Fix drug names** (correct wrong drug matches, see feature 1). Press Ctrl+C in the terminal to stop. Starting it again while it is running just reopens the page.

## Make your first charts

The page opens on the table `all_drugs_joined`. Pick these in the dropdowns:

| # | Chart | Pick | You should see |
|---|---|---|---|
| 1 | Spending by drug class | Chart type *Grouped summary*, Group by `atc_class_name`, Summary `sum`, Value `total_spending_2024` | Bars. Top: *Unclassified* $27.7B (vaccines, immune globulins and other drugs with no class), *Direct factor Xa inhibitors* $27.0B, GLP-1 analogues $20.6B |
| 2 | Part D vs Part B, drugs in both | *Scatter plot*, X `partd_spending_2024`, Y `partb_spending_2024`; open *Filter rows*, tick it, Column `in_part_b`, Condition `=`, Value `1` | 440 dots, one per drug found in both files |
| 3 | One brand over time | Dataset `spending_by_year`, *Trend over time*, Time column `Year`, Summary `sum`, Value `spending`; filter Column `Brnd_Name`, `=`, `Eliquis` | A rising line from $9.9B (2020) to $20.8B (2024) |

Hover over a bar or dot to see its values. Open **Show data** under any chart for the table behind it.

## The four features

### 1. Drug name map

**What it does:** turns every drug name into one key (its active ingredients, sorted) and a drug class, so `Apixaban`, `APIXABAN` and `Apixaban*` become `apixaban`. It removes salt words (hydrochloride, sodium), trailing `*` and case differences, splits combinations like `A/B`, then matches each ingredient exactly, by prefix, or fuzzily, with manual overrides first. Drug classes (ATC, the WHO system) come from NLM RxClass.

**Where:** `data_pipeline/data_normalizer.py`, `data_pipeline/atc_lookup.py`, the result `fixtures/drug_name_map.csv` (also loaded as the table `drug_name_map`), and `GET /normalize?name=apixaban` on the API.

**Change a wrong match** (two ways, same result):

1. *In the app:* open **Fix drug names**. It lists the uncertain matches, biggest spending first. Type the right drug in the *New key* column and press **Save fixes**.
2. *In Excel:* On the dashboard app, first hover over the table with your cursor, along the top right of it there is an option to download the full map as a csv, change the `canonical_key` of the rows you want, upload the file back, check the list of changes it shows, and press **Apply these changes**. Only rows whose key you changed are used.

Either way, your fixes are saved as lines in `fixtures/drug_name_overrides.csv` and the map and joined tables rebuild by themselves (up to a minute). You never edit `drug_name_map.csv` by hand; it is regenerated from the CMS files plus that overrides file.

**Limits:** 80% of Part D drugs (95% of spending) have a class; the rest show as "Unclassified", mostly vaccines, immune globulins and some insulins. It works on generic names, not brand names. 81 prefix/fuzzy matches have not been checked by hand. A combination drug gets the class of its first ingredient that has one. It only knows the three bundled files.

### 2. SQL joining

**What it does:** joins Part D, Part B and the geography file in SQL, using the name map, into one row per drug. Each file is first matched to the map and summed per key, so a drug can never appear twice. Joined on the key, 440 drugs appear in both Part D and Part B; joined on raw names only 300 do.

```sql
FROM part_d_spending p
JOIN drug_name_map m ON m.source = 'part_d' AND m.raw_name = p.Gnrc_Name
WHERE p.Mftr_Name = 'Overall'            -- skip per-manufacturer rows, or totals double
GROUP BY m.canonical_key                 -- one row per drug, then LEFT JOIN the other files on it
```

**Where:** `src/joins.py` (the SQL and a check that every total still matches its source file), `src/load_fixtures.py` (loads the files and runs the join), `run_app.py` runs it on first start. Tables it produces:

| Table | One row per | Columns worth knowing |
|---|---|---|
| `all_drugs_joined` | drug (2,045) | `atc_class_name`, `canonical_key`, `total_spending_2024` (Part D + Part B), `partd_…`, `partb_…` (spending, claims, benes), `geo_claims`, `geo_drug_cost`, `in_part_d` / `in_part_b` / `in_geography` (1 or 0) |
| `spending_by_year` | brand per year | `Brnd_Name`, `Gnrc_Name`, `atc_class_name`, `Year`, `spending`, `claims`, `beneficiaries` |
| `part_d_spending`, `part_b_spending`, `part_d_geography` | the raw files | everything, one column per year |
| `drug_name_map` | name | the map from feature 1 |

**Limits:** 74 Part B rows have no generic name (skin grafts and wound products, 13% of Part B spending) and are left out of `all_drugs_joined`; they are still in `part_b_spending`. Beneficiary and prescriber counts add across brands, so a person on two brands is counted twice. Drugs missing from a file show blank, not 0.

### 3. Upload your own data

**What it does:** the **Upload data** page takes a CSV and the name of its drug column, matches the names to the drug map, and stores it as a new dataset you can chart. It shows how many names matched and lists the ones that did not (most rows first), with a suggested match filled in where one is close. Edit the *Drug key* column and press Save fixes; the fixes are saved to `fixtures/drug_name_overrides.csv` and the table is re-matched at once.

**Where:** `pages/upload.py`, `POST /datasets/upload` (`src/map_routes.py`, `src/name_map_admin.py`). The new table gets three extra columns: `canonical_key`, `match_method`, `atc_class_name`. Built-in table names cannot be reused, and files over 50 MB are refused. Uploads live in `data/datasets.db` only; deleting it removes them.

### 4. Visualizations

**What it does:** a Streamlit page that charts any table, with no code. Chart types: *Grouped summary* (bars: total or average per group), *Trend over time*, *Scatter plot*, *Distribution (histogram)*, *Summary statistics*, *Compare two datasets*, *Clusters*. *Filter rows* limits any chart to matching rows.

**Where:** `pages/visualize.py` (the page) and `src/visualization/` (the API behind it: `/visual/tables`, `/visual/chart`).

**Limits:** it lists every column of a table, so the joined table is the easiest place to start. Do not sum `part_d_spending` (it has the `Overall` row plus one row per manufacturer).

## Troubleshooting

| You see | Fix |
|---|---|
| "Can't reach the API" | Run `python run_app.py` again; it starts the API for you. |
| Dropdown shows old or missing tables | Delete `data/datasets.db`, run `python run_app.py` again (it reloads everything). |
| `ModuleNotFoundError` | Use `.\venv\Scripts\python`, and run the setup lines again. |
| "Port already in use" | Something else uses port 8000 or 8501. Close it, or it may be an earlier copy of this app. |

## For developers

- Tests: `.\venv\Scripts\python -m pytest tests -v`
- Reload data without starting the app: `.\venv\Scripts\python -m src.load_fixtures`
- Raw API docs (when running): http://127.0.0.1:8000/docs. The app pages call these; you only need them for scripts:

| Endpoint | Does |
|---|---|
| `GET /normalize?name=...` | Key and class for one drug name |
| `GET /map/review` | The uncertain matches the *Fix drug names* page shows |
| `POST /map/override` | Save fixes (a list of raw name to key) and rebuild |
| `GET /map/download`, `POST /map/import` | The whole-map file download and re-upload |
| `POST /map/rebuild` | Rebuild the map and joined tables from the files |
| `POST /datasets/upload` | Add a CSV as a new dataset |
| `GET /visual/tables`, `GET /visual/chart` | What the charts page uses |
- Layout: `main.py` (API), `src/` (storage, SQL joins, loader, visualization API), `data_pipeline/` (the name map and cleaning code), `pages/` (Streamlit), `fixtures/` (CMS files, drug classes, the generated map).
