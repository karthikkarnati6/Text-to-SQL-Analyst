# Querydesk · Text to SQL analyst

A small Streamlit app that turns plain English questions into read-only SQLite queries, retries failed SQL with the database error, then shows a short answer, the SQL used, and the result rows.

## Run it

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:GEMINI_API_KEY="your-gemini-api-key"
streamlit run app.py
```

The model defaults to `gemini-2.5-flash`; set `GEMINI_MODEL` to use another Gemini model. You can also put `GEMINI_API_KEY=...` and `GEMINI_MODEL=...` in a `.env` file or paste your key into the sidebar for the current session. Create a key in [Google AI Studio](https://aistudio.google.com/apikey).

## Data

Start with the sample `customers` and `orders` tables, upload a SQLite database, or upload CSV files (each CSV becomes a table named after its file). All queries run against an in-memory SQLite connection, and the app only executes read-only `SELECT` or `WITH` queries.
