# Medicare Drug Spending Explorer

## Purpose

A tool for **data analysts working with healthcare data** to go from a raw drug dataset to clear charts in minutes, without writing code. Healthcare drug data is hard to combine: every source spells drug names differently (`Apixaban`, `APIXABAN`, `Apixaban*`), and the same drug can be paid for under different programs. This app:

1. **Standardizes drug names** into one key per drug and adds its drug class (feature 1),
2. **Joins datasets** on that key so they can be analyzed together (feature 2),
3. lets analysts **upload their own healthcare CSV** with a drug-name column and match it to the same keys (feature 3), and
4. lets them **build charts by picking options from menus**: grouped summaries, pie charts, trends, comparisons and more (feature 4).

The app is built as Streamlit (the pages) → FastAPI (the API) → SQLite (the database), with repeated chart requests cached.

To show how it works, the app comes with an **example (test) dataset**: Medicare drug spending from CMS for 2020-2024. Every example, test case and number in this README refers to that example dataset; see [About the example dataset](#about-the-example-dataset-medicare-drug-spending).

## Team and features

| Member | Feature | Branch(es) | Tests |
|---|---|---|---|
| Joseph Muslu | 1. Drug name map | `feature/normalizer` | `tests/test_normalizer.py`, `tests/test_map_admin.py` |
| Thomas Byass | 2. SQL joining | `implement/multiple_tables` (merged into `main` by Joseph Muslu through `feature/dataset-api` after merge conflicts) | `tests/test_joins.py`, `tests/test_storage.py` |
| Joseph Muslu | 3. Upload your own data | `feature/data-upload-map-update` | `tests/test_map_admin.py` |
| Anuhya Mandava | 4. Visualizations | `feature/visualizations`, `feature/more-visualizations` | `tests/test_visualizations.py` |

Each feature is described in [The four features](#the-four-features). Run all tests with `.\venv\Scripts\python -m pytest tests -v`.

## Start it

Setup (once), then start. Run these in a terminal inside the project folder (PowerShell shown; on macOS/Linux use `venv/bin/python`).

```powershell
python -m venv venv
.\venv\Scripts\python -m pip install -r requirements.txt
.\venv\Scripts\python run_app.py
```

The first start loads the data (under a minute), then your browser opens the app at http://localhost:8501. The menu on the left has three pages: **Charts** (explore the data), **Upload data** (add your own CSV, see feature 3) and **Fix drug names** (correct wrong drug matches, see feature 1). Press Ctrl+C in the terminal to stop. Starting it again while it is running just reopens the page.

## About the example dataset (Medicare drug spending)

This is the **example dataset bundled with the app for testing and demonstration**. Your own data can be added on the **Upload data** page. All example data comes from **CMS** (the Centers for Medicare & Medicaid Services), the federal agency that runs Medicare. **Medicare** is the U.S. government's health insurance for people 65 and older and some younger people with disabilities. The files cover what Medicare spent on drugs from 2020 to 2024.

### Sources

The CMS files are already included in `fixtures/`, so **nothing needs to be downloaded**: `python run_app.py` loads them on first start. They come from these public datasets:

| File in `fixtures/` | Dataset (publisher) |
|---|---|
| `medicare_part_d_2024.csv`, `medicare_part_d_data_dictionary.pdf` | [Medicare Part D Spending by Drug](https://catalog.data.gov/dataset/medicare-part-d-spending-by-drug) (CMS), 2020-2024 |
| `medicare_part_b_2024.csv` | [Medicare Part B Spending by Drug](https://catalog.data.gov/dataset/medicare-part-b-spending-by-drug) (CMS), 2020-2024 |
| `medicare_part_d_geography_2024.csv` | [Medicare Part D Prescribers - by Geography and Drug](https://catalog.data.gov/dataset/medicare-part-d-prescribers-by-geography-and-drug) (CMS), 2024 |
| `drug_atc_classes.csv` | Drug classes from the [RxClass API](https://rxnav.nlm.nih.gov/RxClassAPIs.html) (National Library of Medicine), which uses the WHO's ATC classification |
| `drug_name_map.csv`, `drug_name_overrides.csv` | Built by this project from the files above (feature 1) |

More background on the spending files: [CMS Drug Spending](https://www.cms.gov/data-research/statistics-trends-and-reports/cms-drug-spending).

### Part D vs Part B

Medicare pays for drugs through two different parts, which is why there are two spending files:

| | **Part D** (prescription drug coverage) | **Part B** (medical insurance) |
|---|---|---|
| What drugs | Drugs you pick up at a pharmacy and take at home: pills, inhalers, insulin pens | Drugs a doctor or nurse gives you in a clinic, hospital outpatient department or doctor's office: infusions, injections, chemotherapy, some vaccines |
| Typical examples | Eliquis (blood thinner), Ozempic (diabetes), Jardiance (diabetes) | Keytruda (cancer infusion), immune globulin infusions |
| Size in 2024 | $288.7B across the drugs in `all_drugs_joined` | $52.7B (not counting 74 Part B rows with no drug name) |

Most drugs appear in only one part. 440 drugs appear in both, usually because the same ingredient comes both as a take-home form and as a clinic-given form.

### The tables

| Table | One row per | What it is |
|---|---|---|
| `part_d_spending` | drug and manufacturer | CMS *Medicare Part D Spending by Drug*: yearly spending, claims and beneficiaries for 2020-2024. Each drug has one `Overall` row (all manufacturers) plus one row per manufacturer, so never sum it without filtering `Mftr_Name = Overall` |
| `part_b_spending` | drug billing code | CMS *Medicare Part B Spending by Drug*, 2020-2024, one row per HCPCS code |
| `part_d_geography` | drug and place | CMS *Part D Prescribers by Geography and Drug* (2024): one `National` row plus one row per state for each drug, so filter `Prscrbr_Geo_Lvl` before summing |
| `drug_name_map` | drug name as spelled in a file | Our map from each spelling to one `canonical_key` and a drug class (feature 1) |
| `all_drugs_joined` | drug (2,045) | All three files joined into one row per drug for 2024 (feature 2). Start here |
| `spending_by_year` | brand per year | Part D spending for each brand, 2020-2024, one row per year. Use it for trends |

### What the columns mean

| Column (or part of a name) | Meaning |
|---|---|
| `Brnd_Name` / `Gnrc_Name` | Brand name (e.g. Eliquis) / generic name, the active ingredient (e.g. apixaban) |
| `canonical_key` | Our single name for a drug: its active ingredient(s), lowercase, so different spellings match |
| `atc_class_name`, `atc_class_id` | The drug's class in the ATC system (e.g. "Direct factor Xa inhibitors"). *Unclassified* means no class was found, mostly vaccines, immune globulins and some insulins |
| `Tot_Spndng_YYYY`, `spending`, `…_spending_2024` | Total spending on the drug that year, in dollars. These are gross amounts, before manufacturer rebates and discounts |
| `Tot_Clms_YYYY`, `claims`, `…_claims_2024` | Number of claims. In Part D, a claim is one prescription fill (first fill or refill) |
| `Tot_Benes_YYYY`, `beneficiaries`, `…_benes_2024` | Number of Medicare enrollees ("beneficiaries") who used the drug |
| `Tot_Dsg_Unts_YYYY` | Number of dosage units dispensed (tablets, milliliters, grams…) |
| `Avg_Spnd_Per_…` | Spending divided by dosage units, claims or beneficiaries |
| `Outlier_Flag_YYYY` | 1 if CMS warns that unusual records distort that year's average cost per unit |
| `Mftr_Name`, `Tot_Mftr` | Manufacturer name (`Overall` = all manufacturers combined), number of manufacturers |
| `partd_…`, `partb_…`, `geo_…` | In `all_drugs_joined`: the value from the Part D file, the Part B file, or the geography file |
| `total_spending_2024` | Part D + Part B spending for the drug in 2024 |
| `in_part_d`, `in_part_b`, `in_geography` | 1 if the drug appears in that file, 0 if not |
| `Prscrbr_Geo_Lvl`, `Prscrbr_Geo_Cd`, `Prscrbr_Geo_Desc` | Geography level (`National` or `State`), state code and state name |
| `Tot_Prscrbrs`, `geo_prescribers` | Number of prescribers (doctors, nurse practitioners…) who prescribed the drug |
| `Tot_Drug_Cst`, `geo_drug_cost` | Total drug cost for the fills in the geography file |
| `Tot_30day_Fills` | Fills converted to 30-day supplies, so a 90-day fill counts as 3 |
| `GE65_…` | The same measures for beneficiaries aged 65 and over only |
| `HCPCS_Cd`, `HCPCS_Desc` | Part B billing code and its description |

### Acronyms

| Acronym | Stands for |
|---|---|
| CMS | Centers for Medicare & Medicaid Services |
| ATC | Anatomical Therapeutic Chemical classification, the World Health Organization's system for grouping drugs by what they treat and how they work |
| WHO | World Health Organization |
| NLM / RxClass | National Library of Medicine / its drug-class lookup service, where our drug classes come from |
| HCPCS | Healthcare Common Procedure Coding System, the billing codes Part B uses |
| ASP | Average Sales Price, the price basis Medicare uses to pay for most Part B drugs (`Avg_DY24_ASP_Price`) |
| CAGR | Compound annual growth rate (`CAGR_Avg_Spnd_Per_Dsg_Unt_20_24`: yearly growth in cost per unit, 2020-2024) |
| LIS | Low-Income Subsidy, Medicare's help paying drug costs for people with limited income (`LIS_Bene_Cst_Shr` = what those beneficiaries paid out of pocket) |
| GE65 | Greater than or equal to 65 years old |
| Benes / Clms / Dsg Unts / Mftr / Spndng | Beneficiaries / claims / dosage units / manufacturer / spending |
| GLP-1 | Glucagon-like peptide-1: diabetes and weight-loss drugs such as Ozempic |
| PD-1 / PD-L1 | Programmed cell death protein 1 / its ligand: cancer immunotherapies such as Keytruda |
| TNF | Tumor necrosis factor: TNF inhibitors such as Humira treat autoimmune diseases like rheumatoid arthritis |
| Factor Xa inhibitors | Blood thinners such as Eliquis and Xarelto, which prevent strokes and blood clots |

## Make your first charts

Using the example dataset, the Charts page opens on the table `all_drugs_joined`. Pick these in the dropdowns:

| # | Chart | Pick | You should see |
|---|---|---|---|
| 1 | Spending by drug class | Chart type *Grouped Summary*, Group by `atc_class_name`, Summary `sum`, Value `total_spending_2024` | Bars. Top: *Unclassified* $27.7B (vaccines, immune globulins and other drugs with no class), *Direct factor Xa inhibitors* $27.0B, GLP-1 analogues $20.6B |
| 2 | Part D vs Part B, drugs in both | *Scatter Plot*, X `partd_spending_2024`, Y `partb_spending_2024`; open *Filter Rows*, tick it, Column `in_part_b`, Condition `=`, Value `1` | 440 dots, one per drug found in both files |
| 3 | One brand over time | Dataset `spending_by_year`, *Trend Over Time*, Time column `Year`, Summary `sum`, Value `spending`; filter Column `Brnd_Name`, `=`, `Eliquis` | A rising line from $9.9B (2020) to $20.8B (2024) |

Hover over a bar or dot to see its values. Open **Show Data** under any chart for the table behind it.

## The four features

### 1. Drug name map (Joseph Muslu, branch `feature/normalizer`)

**What it does:** turns every drug name into one key (its active ingredients, sorted) and a drug class, so `Apixaban`, `APIXABAN` and `Apixaban*` become `apixaban`. It removes salt words (hydrochloride, sodium), trailing `*` and case differences, splits combinations like `A/B`, then matches each ingredient exactly, by prefix, or fuzzily, with manual overrides first. Drug classes (ATC, the WHO system) come from NLM RxClass.

**Where:** `data_pipeline/data_normalizer.py`, `data_pipeline/atc_lookup.py`, the result `fixtures/drug_name_map.csv` (also loaded as the table `drug_name_map`), and `GET /normalize?name=apixaban` on the API.

**Change a wrong match** (two ways, same result):

1. *In the app:* open **Fix drug names**. It lists the uncertain matches, biggest spending first. Type the right drug in the *New key* column and press **Save fixes**.
2. *In Excel:* On the dashboard app, first hover over the table with your cursor, along the top right of it there is an option to download the full map as a csv, change the `canonical_key` of the rows you want, upload the file back, check the list of changes it shows, and press **Apply these changes**. Only rows whose key you changed are used.

Either way, your fixes are saved as lines in `fixtures/drug_name_overrides.csv` and the map and joined tables rebuild by themselves (up to a minute). You never edit `drug_name_map.csv` by hand; it is regenerated from the CMS files plus that overrides file.

**Tests:** `tests/test_normalizer.py` (18 tests: cleaning names and salt words, splitting combinations, exact/prefix/fuzzy matching, overrides, building the map, drug classes, the `/normalize` endpoint) and the drug-map tests in `tests/test_map_admin.py` (review list, saving fixes, download and re-upload of the map).

**Limits:** 80% of Part D drugs (95% of spending) have a class; the rest show as "Unclassified", mostly vaccines, immune globulins and some insulins. It works on generic names, not brand names. 81 prefix/fuzzy matches have not been checked by hand. A combination drug gets the class of its first ingredient that has one. It only knows the three bundled files.

### 2. SQL joining (Thomas Byass; integrated into `main` by Joseph Muslu, branch `feature/dataset-api`)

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

**Tests:** `tests/test_joins.py` (13 tests: one row per drug, totals match their source files, no double counting) and `tests/test_storage.py` (3 tests: saving a table with numeric columns, replacing it, rejecting unsafe table names).

**Limits:** 74 Part B rows have no generic name (skin grafts and wound products, 13% of Part B spending) and are left out of `all_drugs_joined`; they are still in `part_b_spending`. Beneficiary and prescriber counts add across brands, so a person on two brands is counted twice. Drugs missing from a file show blank, not 0.

### 3. Upload your own data (Joseph Muslu, branch `feature/data-upload-map-update`)

**What it does:** the **Upload data** page takes a CSV and the name of its drug column, matches the names to the drug map, and stores it as a new dataset you can chart. It shows how many names matched and lists the ones that did not (most rows first), with a suggested match filled in where one is close. Edit the *Drug key* column and press Save fixes; the fixes are saved to `fixtures/drug_name_overrides.csv` and the table is re-matched at once.

**Where:** `pages/upload.py`, `POST /datasets/upload` (`src/map_routes.py`, `src/name_map_admin.py`). The new table gets three extra columns: `canonical_key`, `match_method`, `atc_class_name`. Built-in table names cannot be reused, and files over 50 MB are refused. Uploads live in `data/datasets.db` only; deleting it removes them.

**Tests:** the upload tests in `tests/test_map_admin.py` (matching names and storing the table, rejecting bad input, suggestions for close matches, saved fixes applying to the next upload).

### 4. Visualizations (Anuhya Mandava, branches `feature/visualizations` and `feature/more-visualizations`)

**What it does:** the **Charts** page charts any stored table, with no code. Pick a dataset and a chart type:

| Chart type | What it shows |
|---|---|
| Grouped Summary | Count, sum, average, minimum or maximum per group, as bars, a line, or a **pie**. Options: *Group the Rest into Other* (one gray bar for every group past the limit) and *Show as % of Total* (each group's share; count or sum only) |
| Compare Columns | Several number columns of one table side by side per group, e.g. Part D vs Part B spending per drug class |
| Trend Over Time | A total or average per year or date, with an optional rolling average |
| Scatter Plot, Clusters | Two number columns; *Clusters* colors the points by k-means group |
| Distribution (Histogram) | How the values of one number column are spread out |
| Summary Statistics | Missing values, distinct values, mean, median, min and max for every column |
| Compare Two Datasets | The same grouped summary from two tables, side by side |

*Filter Rows* limits any chart to matching rows. Each column is classified as a **number**, **category** or **time** column (see *How Each Column Can Be Used*). Bars, pies and comparisons only group by **category** columns (text, or whole numbers with at most 20 values like `Year`); continuous numbers like spending are never offered as groups, and the API rejects them with a 400. Chart types the dataset cannot support are hidden, with the reason shown.

**Design:** labels and titles use Title Case, and table, column and drug names appear exactly as stored. Every chart uses one colorblind-checked palette in a fixed order (first series blue, second orange, third green...), *Other* is always gray, and the widgets use the same blue (`.streamlit/config.toml`). Category bars are horizontal so long drug-class names stay readable. Hover over any mark for its values; *Show Data* shows the table behind every chart.

**Where:** `pages/visualize.py` (the page) and `src/visualization/` (the API): `queries.py` (one SQL query per chart type), `cache.py` (caching), `routes.py` (`GET /visual/tables`, `GET /visual/tables/{table}/columns`, `GET /visual/chart`). Every chart goes through `GET /visual/chart`; its `chart_type` parameter selects the query. Table and column names are checked against the database before they go into SQL, and values use `?` placeholders.

**Caching:** chart results are cached in FakeRedis. Each key contains every table the chart reads and every request parameter, so different settings never share a result. Entries expire after 5 minutes, and the upload and drug-map endpoints clear the cache after they change data, so charts never show outdated results. The caption under each chart says *Served from cache* or *Fresh from the database*.

**Tests:** `tests/test_visualizations.py` (12 tests): grouped averages, trend and rolling average, filters, histogram, dataset comparison, summary statistics, clustering, caching and invalidation, column type detection and rules, top groups with Other, share of total, comparing columns, and 404/400/422 errors.

**Limits:** do not sum `part_d_spending` or `part_d_geography` (they hold summary rows plus detail rows, so totals double); use `all_drugs_joined` or `spending_by_year`. Column types are detected automatically, so unusual date formats are not recognized as time. A pie shows at most 7 groups plus Other. Results can be up to 5 minutes old if data changes outside the app.

#### Try it: test cases for the Charts page

Start the app (`python run_app.py`), open **Charts**, and pick these. Values are for the bundled CMS data. Each case lists what to pick, what you should see, and what it means.

**1. Which drug classes cost Medicare the most?**
Dataset `all_drugs_joined` → Grouped Summary, group by `atc_class_name`, Sum of `total_spending_2024`, show as Bar.
*Expect:* horizontal bars, largest first: Unclassified ($27.7B), Direct factor Xa inhibitors ($27.0B), Glucagon-like peptide-1 (GLP-1) analogues ($20.6B).
*Means:* after the unclassified drugs, Medicare's biggest drug costs in 2024 were blood thinners (mostly Eliquis, $20.8B) and GLP-1 diabetes drugs (mostly Ozempic, $13.0B).

**2. How much of the total do the top classes make up? (pie)**
Same as 1, show as **Pie**, 5 largest groups.
*Expect:* 6 slices: the 5 largest classes plus a gray Other slice (about 70% of spending, 402 smaller classes). Hover a slice for its %.
*Means:* even the largest single group is only about 8% of the total. Drug spending is spread across hundreds of classes rather than dominated by a few.

**3. Each class as a percent of the total (bars)**
Same as 1, Bar, tick *Group the Rest into Other* and *Show as % of Total*.
*Expect:* the x-axis is % of total, a gray Other bar is added, and all bars add up to 100%.
*Means:* the same message as the pie, but easier to compare classes of similar size, since bar lengths are easier to read than slice angles.

**4. How spending is split across years**
Dataset `spending_by_year` → Grouped Summary, group by `Year`, Sum of `spending`, Pie.
*Expect:* 5 slices, from 2020 (16.0%) to 2024 (23.8%).
*Means:* each year's Part D spending was larger than the year before, so the later years take bigger slices.

**5. Part D vs Part B spending per class**
Dataset `all_drugs_joined` → Compare Columns, group by `atc_class_name`, Sum, columns `partd_spending_2024` and `partb_spending_2024`.
*Expect:* blue (Part D) and orange (Part B) bars per class. Part D dominates the top classes; Unclassified has about $13.8B in each.
*Means:* the most expensive classes are take-home pharmacy drugs (Part D). Unclassified is split because it includes clinic-given products like immune globulin infusions, which Part B pays for.

**6. Which classes are mainly clinic-given (Part B)?**
Same as 5, but pick `partb_spending_2024` first.
*Expect:* sorted by Part B instead: Unclassified, then PD-1/PD-L1 inhibitors ($10.0B Part B vs $0.3B Part D).
*Means:* PD-1/PD-L1 inhibitors such as Keytruda are cancer immunotherapies given by IV infusion in a clinic, so Part B pays for almost all of them.

**7. How Part D spending changed over time**
Dataset `spending_by_year` → Trend Over Time, `Year`, Sum of `spending`, rolling window 3.
*Expect:* a blue yearly line rising from about $194B (2020) to $289B (2024), with an orange smoothed line.
*Means:* Part D drug spending grew about 49% in four years. The orange rolling average (each point averages up to the last 3 years) shows the overall direction without year-to-year bumps.

**8. Grouping drugs by spending pattern (clusters)**
Dataset `all_drugs_joined` → Clusters, X `total_spending_2024`, Y `partd_spending_2024`, 3 clusters.
*Expect:* points in blue, orange and green; the few biggest-spending drugs form their own clusters.
*Means:* most drugs cost relatively little and sit together near the origin, while a handful (like apixaban/Eliquis and semaglutide/Ozempic) cost far more. Points on the diagonal are almost all Part D; points well below it also have Part B spending.

**9. Caching**
Any chart: change a setting, then change it back.
*Expect:* the caption changes from *Fresh from the database* to *Served from cache*.
*Means:* the second request reused the saved result instead of querying the database again.

**10. Only category columns can group bars**
Dataset `all_drugs_joined` → Grouped Summary: open the *Group by* dropdown.
*Expect:* only category columns are listed (e.g. `atc_class_name`, `canonical_key`, `in_part_d`), never spending columns.
*Means:* grouping by a dollar amount would make one bar for almost every drug, which tells you nothing, so the app only offers columns with a manageable number of distinct values.

Error handling (paste into the browser while the app runs):

| URL | Expected |
|---|---|
| `http://127.0.0.1:8000/visual/chart?table=all_drugs_joined&chart_type=aggregate&group_by=total_spending_2024` | 400: grouping by a continuous number is rejected |
| `http://127.0.0.1:8000/visual/chart?table=all_drugs_joined&chart_type=aggregate&group_by=atc_class_name&agg=avg&value=total_spending_2024&share=true` | 400: share of total only works with count or sum |
| `http://127.0.0.1:8000/visual/chart?table=nope&chart_type=summary` | 404: unknown table |
| `http://127.0.0.1:8000/visual/chart?table=all_drugs_joined&chart_type=pie` | 422: not a chart type the API accepts |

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
