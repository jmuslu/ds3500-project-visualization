"""Streamlit page: upload a CSV, match its drug names, and add it to the chart datasets."""
import io
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

st.title("Upload data")
st.write("Add your own CSV. Its drug names are matched to the drug map so it can be charted with the rest.")

uploaded = st.file_uploader("CSV file", type="csv")
if uploaded is None:
    st.stop()

preview = pd.read_csv(io.BytesIO(uploaded.getvalue()), nrows=5)
st.dataframe(preview, use_container_width=True)

default_name = "".join(c if c.isalnum() else "_" for c in uploaded.name.rsplit(".", 1)[0]).lower()
table_name = st.text_input("Name for the new dataset", value=default_name)
drug_column = st.selectbox("Which column holds the drug names?", list(preview.columns))

if st.button("Upload", type="primary"):
    try:
        response = requests.post(
            f"{API_URL}/datasets/upload",
            files={"file": (uploaded.name, uploaded.getvalue(), "text/csv")},
            data={"table_name": table_name, "drug_column": drug_column},
            timeout=120,
        )
    except requests.RequestException:
        st.error("Can't reach the API. Is the FastAPI server running?")
        st.stop()
    if response.status_code != 200:
        st.error(f"Error {response.status_code}: {response.json().get('detail', response.text)}")
        st.stop()

    report = response.json()
    st.success(
        f"Saved **{report['table']}** ({report['rows']} rows). "
        f"{report['matched_names']} of {report['unique_names']} drug names matched."
    )
    if report["unmatched_count"]:
        st.warning(f"{report['unmatched_count']} names did not match. Fix them on **Fix drug names**, "
                   "then upload again to apply the fixes.")
        st.dataframe(pd.DataFrame({"unmatched name": report["unmatched_names"]}), hide_index=True)
    st.info("Open **Charts** and pick the new dataset.")
