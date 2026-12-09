"""Streamlit page: review and fix drug names the map is unsure about."""
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

st.title("Fix drug names")
st.write(
    "These names were matched by guesswork or have no drug class. Biggest spending first. "
    "Type the right drug key in **New key** for any row you want to fix, then press Save."
)


def call_api(method, path, **kwargs):
    """Call the API; return the JSON, or show an error and return None."""
    try:
        response = requests.request(method, f"{API_URL}{path}", timeout=300, **kwargs)
    except requests.RequestException:
        st.error("Can't reach the API. Is the FastAPI server running?")
        return None
    if response.status_code != 200:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        st.error(f"Error {response.status_code}: {detail}")
        return None
    return response.json()


limit = st.slider("How many rows to show", 20, 500, 100, step=20)
rows = call_api("GET", "/map/review", params={"limit": limit})
if rows is None:
    st.stop()
if not rows:
    st.success("Nothing to review.")
    st.stop()

table = pd.DataFrame(rows)
table["New key"] = ""
edited = st.data_editor(
    table,
    hide_index=True,
    use_container_width=True,
    disabled=[c for c in table.columns if c != "New key"],
    column_config={"spending_2024": st.column_config.NumberColumn("Spending 2024", format="$%.0f")},
)

fixes = edited[edited["New key"].str.strip() != ""]
st.caption(f"{len(fixes)} fix(es) ready")
if st.button("Save fixes", type="primary", disabled=fixes.empty):
    payload = {"overrides": [
        {"raw_name": raw, "canonical_key": key}
        for raw, key in zip(fixes["raw_name"], fixes["New key"].str.strip())
    ]}
    with st.spinner("Saving and rebuilding the joined tables (up to a minute)..."):
        result = call_api("POST", "/map/override", json=payload)
    if result:
        st.success(f"Saved {result['saved']} fix(es) and rebuilt the data. Reload to see the new list.")
