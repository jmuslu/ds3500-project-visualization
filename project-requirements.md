# Project Requirements and Workflow

Condensed from the Class 22 (project kickoff, 2026-11-24) and Class 23 (working session, 2026-12-01) handouts. We are on the **Interactive Visualization** track.

## Architecture

Streamlit (UI) → FastAPI (endpoints) → SQLite (data source), with cached responses for repeated queries.

## What each member must deliver

- At least one meaningful feature, implemented end to end (SQL query → API endpoint → Streamlit input/output) and connected to the same application.
- Demonstrate it in the final presentation.
- Merge it into `main` through a reviewed PR.

Agree on request/response shapes up front so one person can build an endpoint while another builds its display (e.g. `{"prediction": 120.5}`).

### Feature table (fill in and move to README)

| Member | Feature | What a user can do |
|--------|---------|--------------------|
|        |         |                    |
|        |         |                    |
|        |         |                    |
|        |         |                    |

### Feature ideas (optional)

| Feature | User benefit |
|---------|--------------|
| Category or date filter | Explore a relevant subset of the data |
| Comparison chart | Compare groups using the same measure |
| Detail table linked to a summary | Inspect the records behind a result |

Example branches: `feature/filter-api`, `feature/trend-chart`.

## Core targets (Visualization track)

- Core SQL queries and analysis endpoints are complete.
- Main Streamlit inputs, tables and charts are connected to the API.
- Repeated query/analysis responses are cached with **parameter-dependent keys**.
- Cache invalidation is checked after data changes, or TTL expiry is used for data the app does not modify.
- SQLite is the source of data for the API workflow.

Finish one complete Streamlit → FastAPI → result workflow before expanding scope.

## Planning checklist

- Who is the user, what question or task does the app help with, and which dataset do we use?
- Shared structure: folders and files, created by one member on `setup/project-structure`, reviewed and merged before anyone branches.
- Data: what SQLite stores and which queries the API uses.
- Endpoints: what each request and response contains.
- Streamlit: which inputs and outputs connect to which endpoints.
- Data prep: everyone can access the dataset; inspect columns, types and missing values; decide what processing is needed.

## Git workflow

One shared repository; everyone clones it. Never commit directly to `main`.

```bash
git checkout main && git pull origin main      # start from the latest main
git checkout -b feature/your-feature           # one branch per feature
git add <files> && git commit -m "message"
git push -u origin feature/your-feature
```

1. Open a PR on GitHub with base `main`, compare `feature/your-feature`.
2. A different teammate reviews (Files changed → comment or Approve).
3. Merge on GitHub, then `git checkout main && git pull origin main` locally.

If a teammate merges while you are still working, bring their changes into your branch:

```bash
git fetch origin
git merge origin/main     # resolve conflicts with your teammate if any, then git add + commit
```

## Done-for-the-session checklist

- One working Streamlit → FastAPI → result workflow.
- SQLite connected to that workflow.
- Functioning charts and repeated-response caching.
- Each member's feature implemented, or clearly in progress on its branch.
- Completed PRs reviewed and merged into `main`.
- Remaining tasks and owners recorded in the README or a team task list.
