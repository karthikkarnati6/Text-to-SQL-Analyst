import os
import re
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

st.set_page_config(page_title="Querydesk · Text to SQL", page_icon="⌕", layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@400;500;600;700&display=swap');
:root { --ink:#17211d; --muted:#78827c; --line:#e7eae5; --green:#236c4a; --paper:#fbfcfa; }
.stApp { background:var(--paper); color:var(--ink); font-family:'DM Sans',sans-serif; }
h1,h2,h3 { font-family:'Space Grotesk',sans-serif !important; letter-spacing:-.04em; }
.block-container { padding-top:2rem; max-width:1220px; }
.hero { padding:1rem 0 1.8rem; border-bottom:1px solid var(--line); margin-bottom:1.8rem; }
.eyebrow { color:var(--green); font-size:.72rem; letter-spacing:.16em; text-transform:uppercase; font-weight:700; }
.hero h1 { font-size:2.5rem; margin:.45rem 0 .35rem; }
.hero p { color:var(--muted); margin:0; font-size:1rem; }
.panel { background:white; border:1px solid var(--line); border-radius:14px; padding:1.15rem 1.25rem; }
.result-head { color:var(--muted); font-size:.78rem; text-transform:uppercase; letter-spacing:.1em; font-weight:700; }
div[data-testid="stSidebar"] { background:#f4f6f2; border-right:1px solid var(--line); }
div.stButton > button[kind="primary"] { background:#236c4a; border-color:#236c4a; border-radius:9px; font-weight:700; }
div[data-testid="stCode"] { border:1px solid var(--line); border-radius:10px; }
</style>
""", unsafe_allow_html=True)


DEMO = {
    "customers": pd.DataFrame([
        {"customer_id": 1, "name": "Maya Chen", "city": "San Francisco", "segment": "Business"},
        {"customer_id": 2, "name": "Noah Patel", "city": "New York", "segment": "Consumer"},
        {"customer_id": 3, "name": "Iris Johnson", "city": "Austin", "segment": "Business"},
        {"customer_id": 4, "name": "Leo Garcia", "city": "Seattle", "segment": "Consumer"},
        {"customer_id": 5, "name": "Ava Kim", "city": "San Francisco", "segment": "Consumer"},
    ]),
    "orders": pd.DataFrame([
        {"order_id": 1001, "customer_id": 1, "order_date": "2025-01-10", "product": "Desk lamp", "category": "Home", "amount": 84.00, "status": "Delivered"},
        {"order_id": 1002, "customer_id": 2, "order_date": "2025-01-12", "product": "Wireless mouse", "category": "Electronics", "amount": 39.50, "status": "Delivered"},
        {"order_id": 1003, "customer_id": 1, "order_date": "2025-02-03", "product": "Notebook set", "category": "Office", "amount": 26.00, "status": "Delivered"},
        {"order_id": 1004, "customer_id": 3, "order_date": "2025-02-14", "product": "Monitor", "category": "Electronics", "amount": 329.00, "status": "Shipped"},
        {"order_id": 1005, "customer_id": 4, "order_date": "2025-03-01", "product": "Coffee table", "category": "Home", "amount": 245.00, "status": "Delivered"},
        {"order_id": 1006, "customer_id": 5, "order_date": "2025-03-07", "product": "Keyboard", "category": "Electronics", "amount": 79.00, "status": "Processing"},
        {"order_id": 1007, "customer_id": 2, "order_date": "2025-03-19", "product": "Desk lamp", "category": "Home", "amount": 84.00, "status": "Delivered"},
        {"order_id": 1008, "customer_id": 3, "order_date": "2025-04-02", "product": "Notebook set", "category": "Office", "amount": 26.00, "status": "Delivered"},
    ]),
}


def build_database(uploaded_db, csv_files):
    connection = sqlite3.connect(":memory:")
    if uploaded_db:
        connection.deserialize(uploaded_db.getvalue())
    elif csv_files:
        for file in csv_files:
            table = re.sub(r"\W+", "_", Path(file.name).stem).strip("_").lower() or "data"
            pd.read_csv(file).to_sql(table, connection, index=False, if_exists="replace")
    else:
        for table, frame in DEMO.items():
            frame.to_sql(table, connection, index=False)
    connection.execute("PRAGMA query_only = ON")
    return connection


def schema_for(connection):
    tables = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    lines = []
    for (table,) in tables:
        columns = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
        lines.append(f"{table}({', '.join(f'{c[1]} {c[2] or "TEXT"}' for c in columns)})")
    return "\n".join(lines)


def extract_sql(text):
    match = re.search(r"```(?:sql)?\s*(.*?)```", text, re.I | re.S)
    return (match.group(1) if match else text).strip().rstrip(";") + ";"


def is_read_only(sql):
    cleaned = re.sub(r"--[^\n]*|/\*.*?\*/", "", sql, flags=re.S).strip()
    return bool(re.match(r"^(SELECT|WITH)\b", cleaned, re.I)) and not re.search(r";\s*\S", cleaned)


def llm_query(client, model, question, schema, previous_sql=None, error=None):
    retry_context = ""
    if previous_sql:
        retry_context = f"\nYour previous SQL failed. SQL:\n{previous_sql}\nDatabase error: {error}\nFix the SQL and return a corrected query."
    response = client.models.generate_content(
        model=model,
        contents=f"Schema:\n{schema}\n\nQuestion: {question}{retry_context}",
        config=types.GenerateContentConfig(
            system_instruction="Translate the user's request into one SQLite SELECT query. Use only the supplied schema. Never modify data or schema. Return only SQL, with no prose or markdown.",
            temperature=0,
        ),
    )
    return extract_sql(response.text or "")


def answer_for(client, model, question, sql, rows):
    if client:
        try:
            response = client.models.generate_content(
                model=model,
                contents=f"Question: {question}\nSQL: {sql}\nResult rows: {rows[:100]}",
                config=types.GenerateContentConfig(
                    system_instruction="Answer the user's data question clearly and briefly using only the query result provided. State key values and mention if no rows were returned.",
                ),
            )
            return response.text or "Query completed."
        except Exception:
            pass
    return f"The query returned {len(rows)} row{'s' if len(rows) != 1 else ''}. See the result table below."


with st.sidebar:
    st.markdown("### Data source")
    st.caption("Choose a database or try the sample shop data.")
    uploaded_db = st.file_uploader("SQLite database", type=["db", "sqlite", "sqlite3"])
    csv_files = st.file_uploader("Or add CSV tables", type=["csv"], accept_multiple_files=True)
    st.divider()
    st.markdown("### LLM connection")
    env_key = os.getenv("GEMINI_API_KEY", "")
    api_key = st.text_input("Gemini API key", value=env_key, type="password", help="Or set GEMINI_API_KEY in your environment.")
    model = st.text_input("Gemini model", value=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    st.caption("Your key is used for this session and is not saved by the app.")

st.markdown("""
<div class="hero">
  <div class="eyebrow">Querydesk · Data workspace</div>
  <h1>Ask your data a question.</h1>
  <p>Write it in plain English. Get a clear answer and the SQL behind it.</p>
</div>
""", unsafe_allow_html=True)

try:
    conn = build_database(uploaded_db, csv_files)
    schema = schema_for(conn)
except Exception as exc:
    st.error(f"Could not load this data source: {exc}")
    st.stop()

left, right = st.columns([1.55, 1])
with left:
    st.markdown("#### Your question")
    question = st.text_area("Ask in plain English", placeholder="Which product category generated the most revenue?", height=110, label_visibility="collapsed", key="question")
with right:
    st.markdown("#### Try one of these")
    examples = ["Which product category generated the most revenue?", "Show each customer's total spend", "How many orders were delivered?"]
    st.caption("\n\n".join(f"• {example}" for example in examples))

run = st.button("✦  Generate answer", type="primary", disabled=not question.strip())
with st.expander("View database schema", expanded=False):
    st.code(schema or "No tables found", language="text")

if run:
    if not api_key:
        st.error("Add your Gemini API key in the sidebar to generate SQL.")
        st.stop()
    client = genai.Client(api_key=api_key)
    sql = None
    result = None
    with st.status("Thinking through your question…", expanded=True) as status:
        for attempt in range(3):
            try:
                sql = llm_query(client, model, question, schema, sql if attempt else None, error if attempt else None)
                if not is_read_only(sql):
                    raise ValueError("Only read-only SELECT queries are allowed.")
                result = pd.read_sql_query(sql, conn)
                status.update(label="Answer ready", state="complete", expanded=False)
                break
            except Exception as exc:
                error = str(exc)
                if attempt == 2:
                    status.update(label="Could not complete this query", state="error", expanded=True)
                    st.error(f"I tried three times but could not run a valid query. Last error: {error}")
    if result is not None:
        with st.container(border=True):
            st.markdown('<div class="result-head">Answer</div>', unsafe_allow_html=True)
            st.markdown(answer_for(client, model, question, sql, result.to_dict(orient="records")))
            st.markdown('<div class="result-head" style="margin-top:1.25rem">SQL used</div>', unsafe_allow_html=True)
            st.code(sql, language="sql")
            st.markdown('<div class="result-head" style="margin-top:1rem">Query results</div>', unsafe_allow_html=True)
            st.dataframe(result, use_container_width=True, hide_index=True)

st.markdown("<div style='margin-top:3rem;color:#9aa29c;font-size:.75rem'>Querydesk · SQLite read-only analysis</div>", unsafe_allow_html=True)
