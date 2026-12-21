# Universal SQL Data Analyst Agent

[![Eval and Security Gate](https://github.com/rma10000/universal-sql-analyst-agent/actions/workflows/evalsnsg.yaml/badge.svg)](https://github.com/rma10000/universal-sql-analyst-agent/actions/workflows/evalsnsg.yaml)

A local SQL data agent that reads messy CSV, Excel, XML, PPTX, and SQL files, cleans mixed currencies and dates, blocks unsafe queries before they run, and fixes failed SQL automatically (£0 runtime cost)

When client data arrives in messy spreadsheets, XML exports, or slide decks, engineers usually spend hours cleaning currencies, fixing date formats, and debugging broken SQL before answering a single question


## Why I Built This

I built this local SQL data agent to take the manual work out of messy files and safely answer questions in plain English. When you connect a file or database, it cleans mixed currencies and dates with DuckDB functions, blocks unsafe queries before they run, retries and fixes broken SQL, and saves working fixes locally for future runs

## Before and After

A quick look at how automatic data cleaning, read-only SQL checks, and query retries replace manual spreadsheet cleanup and fragile text-to-SQL scripts

* Before: Analysts get raw exports with mixed currencies (£, $, €, ¥), messy date strings, and duplicate rows, forcing hours of manual cleanup before running SQL or risking broken queries that modify or delete 
live tables

![Before and After](docs/before.png)

* After: The tool automatically registers clean_num() and clean_date() functions in DuckDB, scores data quality (0-100), blocks any write or delete commands (DROP, DELETE, UPDATE), fixes failed queries across up 
to 3 retries, and saves working fixes into ChromaDB

![Before and After](docs/after.png)

## System Design

![System Design](docs/universalsqlsystemdesign.svg)

## How It Works

Incoming files and natural language questions move through a four-stage local pipeline backed by DuckDB, Ollama, and ChromaDB

1. Data Loading & Quality Check (`src/data_engine.py`): Loads CSV, XML, PPTX, SQLite, and read-only PostgreSQL tables into DuckDB, registers clean_num() and clean_date() functions, scores data quality (0-100), 
and suggests schema cleanup queries

2. Two-Step Security Check (`src/security.py`): Checks user questions with llama-guard3:1b and parses every SQL query with sqlglot to block any write, delete, or file export commands (DROP, DELETE, UPDATE, 
INSERT, COPY)

3. Auto-Retry & Error Memory (`src/agent.py`, `src/memory.py`): Generates and runs SQL with qwen2.5-coder:3b (up to 3 retries if a query fails), saves real (failed query -> working fix) pairs into ChromaDB with 
nomic-embed-text, and flags schema issues

4. Outlier Checks & Training Export (`src/agent.py`, `src/finetune.py`): Checks query results with scikit-learn IsolationForest to spot unusual numbers, logs local traces to Arize Phoenix, and exports fixed 
queries to JSONL for custom model training

## First Time Setup and Launch

Both the offline pytest eval suite and the local CLI agent execute completely locally with zero API fees (£0 cost)
Type `exit` or press Ctrl+C once finished to stop the local CLI session

### Mac and Linux

```bash
git clone https://github.com/rma10000/universal-sql-analyst-agent.git
cd universal-sql-analyst-agent
python -m venv .venv
source .venv/bin/activate                           # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
ollama pull qwen2.5-coder:3b
ollama pull llama-guard3:1b
ollama pull nomic-embed-text
python -m pytest -v                                 # Run offline tests and SQL firewall checks
python app.py                                       # Seed messy datasets and start the interactive analyst CLI
```

### Windows PowerShell 5.1

```powershell
git clone https://github.com/rma10000/universal-sql-analyst-agent.git
cd universal-sql-analyst-agent
py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
ollama pull qwen2.5-coder:3b
ollama pull llama-guard3:1b
ollama pull nomic-embed-text
python -m pytest -v                                 # Run offline tests and SQL firewall checks
python app.py                                       # Seed messy datasets and start the interactive analyst CLI
```

### Windows PowerShell 7+

```powershell
git clone https://github.com/rma10000/universal-sql-analyst-agent.git
cd universal-sql-analyst-agent
python -m venv .venv
./.venv/Scripts/Activate.ps1
python -m pip install -e ".[dev]"
ollama pull qwen2.5-coder:3b
ollama pull llama-guard3:1b
ollama pull nomic-embed-text
python -m pytest -v                                 # Run offline tests and SQL firewall checks
python app.py                                       # Seed messy datasets and start the interactive analyst CLI
```


## Connecting Files, Databases, and BI Tools

These commands work identically in PowerShell, Mac, and Linux to load multiple sources at once and export clean tables to **Power BI**, **Tableau**, **Looker**, or **Metabase**

* **Power BI, Tableau, and Metabase (`.duckdb` file):**
  ```powershell
  python app.py --excel q1_finance.xlsx --csv payouts.csv --save-db data/bi_ready.duckdb
  ```

* **Looker, Looker Studio, and Tableau (`.parquet` or `.csv` export):**
  ```powershell
  python app.py --excel q1_finance.xlsx --export-bi parquet
  ```

* **Live PostgreSQL and MySQL Databases + Spreadsheets:**
  ```powershell
  python app.py --csv targets.csv --postgres "postgresql://user:pass@localhost:5432/sales" --mysql "mysql://user:pass@localhost:3306/inventory"
  ```

## Rerunning Later

### Mac & Linux

```bash
source .venv/bin/activate
python app.py
```

### Windows PowerShell 5.1

```powershell
.\.venv\Scripts\Activate.ps1
python app.py
```

### Windows PowerShell 7+

```powershell
./.venv/Scripts/Activate.ps1
python app.py
```

## Engineering Trade Offs

Key architectural choices made to prioritize deterministic safety, zero runtime cost, and portability across messy client environments

* Read-only SQL parser over text rules: Uses `sqlglot` to check every query before it runs and block writes or deletes, keeping data read-only no matter what the model outputs

* In-process DuckDB cleaning over custom ETL scripts: Loads CSV, Excel, XML, PPTX, SQLite, PostgreSQL, and MySQL into DuckDB with reusable functions (clean_num, clean_date) so every query uses one consistent SQL 
syntax

* Bounded retries with local training export: Stops retries after 3 attempts to avoid infinite loops and exports fixed queries (`src/finetune.py`) so a small local model can be trained on free Colab GPUs and run 
offline in Ollama

* Safe table loading and real error memory: Renames duplicate columns, ignores internal SQLite system tables, and saves real failed queries with their fixes to ChromaDB so the tool learns from past mistakes

* Direct BI file persistence over custom connectors: Saves cleaned DuckDB files (`--save-db`) for Power BI, Tableau, and Metabase, or exports clean CSV/Parquet files (`--export-bi`) for Looker Studio with zero 
extra infrastructure


## Project Structure

Project Structure layout 

```diff

@@  universal-sql-analyst-agent/ @@

  ├── .github/workflows/evalsnsg.yaml     # Automated pytest and SQL firewall checks
+ ├── app.py                             # CLI entry point, file/BI flags, and local query logs
+ ├── Modelfile                          # Ollama config for loading custom GGUF weights
+ ├── pyproject.toml                     # Project metadata and Python dependencies
  ├── src/
+ │   ├── data_engine.py                 # CSV, Excel, XML, PPTX, SQLite, Postgres, MySQL loaders + cleaning functions + BI exports
+ │   ├── security.py                    # Llama Guard 3 prompt filter + sqlglot read-only SQL check
+ │   ├── memory.py                      # ChromaDB error memory + JSONL training export
+ │   ├── agent.py                       # LangGraph 3-retry query loop + outlier detection
+ │   ├── seed_metrics.py                # Messy multi-currency sample data generator
+ │   └── finetune.py                    # Unsloth custom model training and GGUF export script
  ├── tests/
+ │   └── test_evals.py                  # Unit tests for Excel, BI exports, data loading, and SQL blocking
  └── README.md

```

## Test Results 
![Test Results](docs/universalsqlresults.png)
