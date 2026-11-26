# AI Business Analyst: Chat with Your Data

Upload a CSV or Excel file, ask a question in plain English, and get the SQL, a table, a chart and a short written insight. Everything runs on free tools, including a fully local language model.

![Chat view: a question, a written insight and a monthly revenue line chart](docs/images/chat.png)

## Features

- CSV, TSV and XLSX upload with automatic profiling (types, empty values, ranges, example values) and a cleaning report
- Plain-English questions turned into SQL, with up to two retries when a query fails
- A read-only SQL safety layer with a row limit and a timeout
- Automatic bar, line, pie, scatter or single-number views, always with a table view
- Editable SQL, follow-up questions, chat history, a pinned dashboard, CSV export and print-to-PDF
- A PySpark version of the cleaning job
- Query cache and rate limiting

![Dashboard in dark mode with a bar chart and a donut chart](docs/images/dashboard-dark.png)

## Architecture

```mermaid
flowchart LR
    UI["React web app<br/>upload, chat, charts, dashboard"]
    subgraph API["FastAPI backend"]
        ETL["Ingestion and ETL<br/>profile, clean, load"]
        AGENT["Query agent<br/>question to SQL, chart, insight"]
        GUARD["SQL validator and executor<br/>SELECT only, row limit, timeout"]
    end
    LLM["LLM<br/>Gemini, Groq or Ollama"]
    DUCK[("DuckDB<br/>one file per dataset")]
    APPDB[("SQLite or Postgres<br/>datasets, chats, pins, cache")]
    SPARK["PySpark job<br/>(optional)"]

    UI <-->|REST| API
    ETL --> DUCK
    AGENT <-->|prompt and reply| LLM
    AGENT --> GUARD
    GUARD -->|read-only SELECT| DUCK
    API <--> APPDB
    SPARK -->|Parquet| DUCK
```

## Quick start (Docker)

You need Docker, plus one language model: a free [Gemini](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys) API key, or [Ollama](https://ollama.com) running on your machine (`ollama pull qwen2.5:3b`).

```bash
cp .env.example .env        # Windows: copy .env.example .env
# add a key to .env, or keep it empty to use Ollama
docker compose up --build
```

Open <http://localhost:8080> and choose one of the sample datasets. API documentation is at <http://localhost:8000/docs>. Both ports are bound to your machine only, because the app has no login.

## Development without Docker

Python 3.11 or 3.12 and Node 24.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt
uvicorn app.main:app --app-dir backend --reload
```

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

## Choosing a model

| Provider | Setting | Default model | Notes |
|---|---|---|---|
| Google Gemini | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` | Free tier with rate limits |
| Groq | `GROQ_API_KEY` | `openai/gpt-oss-120b` | Free tier with rate limits |
| Ollama | `OLLAMA_MODEL` | `qwen2.5:3b` | Local and free; slower on a CPU |

Providers are tried in the order given by `LLM_PROVIDERS`; if one is rate limited or down, the next is used. The accuracy figures below were measured with Ollama only. The Gemini and Groq integrations are covered by tests with simulated responses and have not yet been run against the live services.

## How it works

**Ingestion (once per upload).** The file is read as text, then each column is typed (number, date, boolean or text). Column names are tidied, null markers become empty values, `$1,299.00` becomes a number, mixed date formats are parsed, and inconsistent capitalisation in category columns is unified. Missing values are never filled in. Exact duplicate rows are removed only when an ID column shows each row should be unique; otherwise they are reported and kept. With a hosted model, one-line column descriptions are then written in the background.

**Question answering (every question).**

1. Build a prompt from the schema, example values, three sample rows and a few worked examples. The previous query is included only when the question reads like a follow-up.
2. The model returns SQL, which is validated and run on DuckDB. Errors are sent back to the model, up to two retries.
3. The chart type is chosen from the shape of the result, without the model.
4. The model writes a short insight from the result rows. It is replaced by a computed summary if it contains a number that cannot be traced to the rows, or quotes nothing from them. A single value is summarised without calling the model.

## Safety

Model output and user-edited SQL are both treated as untrusted. There are three independent layers:

1. **Validator.** It walks DuckDB's own parse tree, so no second parser can read a query differently from the engine. It allows exactly one `SELECT` over the dataset's table, and blocks file and network access, system tables, settings, and functions that run SQL from a string.
2. **Engine.** Queries use a read-only connection with external access disabled and the configuration locked. Each dataset is a separate database file.
3. **Limits.** Row limit, query timeout, memory limit, upload size limit and rate limits.

Also: CSV exports are protected against spreadsheet formula injection, uploaded XML is parsed with `defusedxml`, and API keys stay on the server.

**Privacy.** With a hosted model, column names, example values, sample rows and result rows are sent to that provider. Set `SEND_SAMPLE_DATA=false` to send only column names and types (insights are then computed locally), or use Ollama. Your question, previous queries and database error messages are still sent.

## Measured results

Measured on 26 November 2026 on a 16 GB Windows laptop, using `qwen2.5:3b` on the CPU. The sample data is synthetic.

| Metric | Target | Result |
|---|---|---|
| SQL correctness, 30-question set | at least 85% | **93.3%** (28 of 30) |
| SQL correctness, 12 held-out questions on a third dataset | (extra check) | **66.7%** (8 of 12) |
| Follow-up questions | (extra check) | 6 of 7 |
| Unsafe SQL blocked | 100% | All 46 attack cases in the tests |
| Full answer time | under 10 s | Median 5.0 s; 25 of 30 under 10 s |
| Query time on a 103 MB file (1.1 million rows) | part of the above | 0.2 s or less per query |
| Retry recovery | at least half | **Not met:** 0 of 2 failed queries recovered |
| New user gets a chart | under 2 minutes | Automated browser run: seconds with the model loaded, about 40 s from a cold start. Not yet tested with people |

How to read these:

- The 30-question score is optimistic. The questions and the prompt were written by the same person on clean sample data. The held-out score is a better guide for new data with this small model.
- The follow-up prompt was adjusted using the follow-up questions, so that score is not independent either.
- The held-out set was run before retries were changed to raise the temperature. A repeat of the two failing questions afterwards still recovered neither.

## Testing and evaluation

```bash
pytest backend/tests                       # unit and integration tests, no model needed
python eval/build_expected.py --check      # expected answers still match the reference SQL
python eval/run_eval.py --providers ollama --full
python eval/run_eval.py --suite holdout    # or: followup
python eval/run_eval.py --providers gemini --delay 5 --min-accuracy 85
python scripts/benchmark.py --mb 100       # ingestion and query timing
```

A result counts as correct when every expected column is present with matching values and row count. Column names may differ, extra columns are allowed, and row order matters only for ranking questions. Details of each run are saved in `eval/results/`.

Query logs separate first-try successes from retries; see `GET /api/metrics`.

CI (`.github/workflows/ci.yml`) runs the tests on SQLite and Postgres, builds the frontend, starts the Docker stack, compares Spark with pandas, and runs the accuracy test when a model API key is set as a repository secret.

## PySpark ETL job

pandas handles uploads because it is faster on small files. The same cleaning is also written in PySpark (local mode) to show the ETL on Spark. It writes Parquet, loads DuckDB and registers the dataset in the app:

```bash
docker compose --profile spark run --rm spark-etl data/samples/ecommerce_orders.csv
```

A test checks that Spark and pandas produce identical tables:

```bash
docker compose --profile spark run --rm --build --entrypoint python spark-etl \
  -m pytest backend/tests/test_spark.py -p no:cacheprovider
```

## Deploy (Render and Vercel)

1. Push this repository to GitHub.
2. **Backend:** in Render choose *New > Blueprint* and select the repository (`render.yaml`). Set `GEMINI_API_KEY` and/or `GROQ_API_KEY`. Render cannot reach an Ollama on your laptop.
3. **Frontend:** in Vercel import the repository with **Root Directory** `frontend`, and set `VITE_API_URL` to the Render URL.
4. Set `CORS_ORIGINS` on Render to the Vercel URL (no trailing slash) and redeploy.
5. Optional: set `DATABASE_URL` to a free Neon or Supabase database, in the form `postgresql+psycopg://USER:PASSWORD@HOST/DB?sslmode=require`.
6. Check the live link end to end, and add the API key as a GitHub repository secret so CI runs the accuracy test.

## Limitations

| Limitation | What it means | What the app does |
|---|---|---|
| The model can write wrong SQL | A confident but wrong answer | Shows editable SQL, asks users to verify |
| Insights are only number-checked | A sentence can attach a real number to the wrong label, mostly when the SQL itself was wrong | Labels AI text as such; `LLM_INSIGHTS=false` turns it off |
| Follow-ups are detected by wording | An unusually phrased follow-up is treated as a new question | Ask the full question |
| One table per dataset | No joins across files | Upload one combined table |
| Descriptive only | No forecasts or reasons why something changed | Insights report observations |
| Ingestion memory is about 10 to 14 times the file size | A 100 MB file needs about 1 GB and about 20 s | Default limit 50 MB, 25 MB on the 512 MB Render plan; one upload processed at a time. Set `MAX_UPLOAD_MB=100` on a larger machine |
| No login | Anyone with the link can see and delete datasets and chats | Warns users; use demo data only |
| Free hosting sleeps and has temporary storage | Slow first request; uploads and SQLite history can disappear | Shows a waking-up message; data can be re-uploaded |
| In-memory rate limit, one server | Not built for scale | Includes a limit shared by all clients |

## Differences from the original plan

- The SQL validator uses DuckDB's parser rather than a separate SQL parsing library.
- Not built: a connected sample Postgres data source and a Prefect or scheduler job.
- PDF export is the browser's print function on the dashboard; CSV export is per answer.

## Two-minute demo outline

1. Load *Ecommerce orders*; open **Data** and point out the cleaning report.
2. Ask for monthly revenue (line chart), then revenue by region (bar chart).
3. Show the SQL, change it, and run it again.
4. Replace the SQL with `DELETE FROM ecommerce_orders` and show that it is blocked.
5. Pin two charts and open the dashboard.
6. Mention one limitation and how you measured accuracy.

## Project layout

```
backend/app/       FastAPI app: ingestion/, agent/, services/, api/, db/
backend/tests/     pytest suite
frontend/          React, TypeScript, Vite, Tailwind, Recharts
eval/              question sets, grader and runner
scripts/           sample data generator and benchmark
data/samples/      two synthetic datasets (e-commerce orders, telecom churn)
```
