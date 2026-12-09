"""Streamlit page: upload a CSV, match its drug names, fix the misses, and chart it."""
import io
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

st.title("Upload data")
st.write("Add your own CSV. Its drug names are matched to the drug map so it can be charted with the rest.")


def send_upload(name, content, table_name, drug_column):
    """POST the file to the API; return the report, or show an error and return None."""
    try:
        response = requests.post(
            f"{API_URL}/datasets/upload",
            files={"file": (name, content, "text/csv")},
            data={"table_name": table_name, "drug_column": drug_column},
            timeout=300,
        )
    except requests.RequestException:
        st.error("Can't reach the API. Is the FastAPI server running?")
        return None
    if response.status_code != 200:
        st.error(f"Error {response.status_code}: {response.json().get('detail', response.text)}")
        return None
    return response.json()


uploaded = st.file_uploader("CSV file", type="csv")
if uploaded is None:
    st.session_state.pop("upload", None)
    st.stop()

content = uploaded.getvalue()
preview = pd.read_csv(io.BytesIO(content), nrows=5)
st.dataframe(preview, use_container_width=True)

default_name = "".join(c if c.isalnum() else "_" for c in uploaded.name.rsplit(".", 1)[0]).lower()
table_name = st.text_input("Name for the new dataset", value=default_name)
drug_column = st.selectbox("Which column holds the drug names?", list(preview.columns))

if st.button("Upload", type="primary"):
    with st.spinner("Uploading and matching drug names..."):
        report = send_upload(uploaded.name, content, table_name, drug_column)
    if report:
        st.session_state["upload"] = {"report": report, "table": table_name, "column": drug_column}

state = st.session_state.get("upload")
if not state:
    st.stop()

report = state["report"]
st.success(
    f"Saved **{report['table']}** ({report['rows']} rows). "
    f"{report['matched_names']} of {report['unique_names']} drug names matched."
)

if report["unmatched_count"]:
    shown = len(report["unmatched_names"])
    st.warning(
        f"{report['unmatched_count']} names did not match"
        + (f" (showing the {shown} on the most rows)" if shown < report["unmatched_count"] else "")
        + ". Where we found a close match it is filled in as a suggestion. Edit **Drug key** to the "
        "right drug, or clear it to skip, then press Save fixes."
    )
    suggestions = report.get("suggestions", {})
    table = pd.DataFrame({
        "unmatched name": report["unmatched_names"],
        "Drug key": [suggestions.get(n, "") for n in report["unmatched_names"]],
    })
    edited = st.data_editor(table, hide_index=True, use_container_width=True, disabled=["unmatched name"])
    fixes = edited[edited["Drug key"].str.strip() != ""]
    st.caption(f"{len(fixes)} fix(es) ready")

    if st.button("Save fixes", disabled=fixes.empty):
        payload = {
            "overrides": [{"raw_name": raw, "canonical_key": key}
                          for raw, key in zip(fixes["unmatched name"], fixes["Drug key"].str.strip())],
            "rebuild": False,  # the upload reads the saved fixes directly; no full rebuild needed
        }
        try:
            saved = requests.post(f"{API_URL}/map/override", json=payload, timeout=60)
        except requests.RequestException:
            st.error("Can't reach the API. Is the FastAPI server running?")
            st.stop()
        if saved.status_code != 200:
            st.error(f"Error {saved.status_code}: {saved.json().get('detail', saved.text)}")
            st.stop()
        with st.spinner("Applying your fixes to the uploaded data..."):
            new_report = send_upload(uploaded.name, content, state["table"], state["column"])
        if new_report:
            st.session_state["upload"] = {**state, "report": new_report}
            st.rerun()

st.info("Open **Charts** and pick the new dataset.")
