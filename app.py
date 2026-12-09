"""Streamlit entry point: one menu for the chart, drug map and upload pages."""
import streamlit as st

pages = [
    st.Page("pages/visualize.py", title="Charts", default=True),
    st.Page("pages/upload.py", title="Upload data"),
    st.Page("pages/drug_map.py", title="Fix drug names"),
]
st.navigation(pages).run()
