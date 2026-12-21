import re
import sqlite3
from pathlib import Path
import duckdb
import pandas as pd
from pptx import Presentation


class DataEngine:
    def __init__(self, db_path: str = ":memory:") -> None:
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(db_path)
        self._register_macros()

    def _register_macros(self) -> None:
        self.con.execute("""
            CREATE OR REPLACE MACRO clean_num(val) AS (
                TRY_CAST(
                    REGEXP_REPLACE(TRIM(CAST(val AS VARCHAR)), '[£$€¥,\\s]', '', 'g')
                    AS DOUBLE
                )
            );
        """)

        self.con.execute("""
            CREATE OR REPLACE MACRO clean_date(val) AS (
                COALESCE(
                    TRY_STRPTIME(TRIM(CAST(val AS VARCHAR)), '%Y-%m-%d')::DATE,
                    TRY_STRPTIME(TRIM(CAST(val AS VARCHAR)), '%d/%m/%Y')::DATE,
                    TRY_STRPTIME(TRIM(CAST(val AS VARCHAR)), '%m/%d/%Y')::DATE,
                    TRY_STRPTIME(TRIM(CAST(val AS VARCHAR)), '%d-%m-%Y')::DATE
                )
            );
        """)

    @staticmethod
    def _sanitize_col(name: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", str(name).strip().lower())
        return re.sub(r"_+", "_", cleaned).strip("_")

    def _dedupe_columns(self, raw_cols: list[str]) -> list[str]:
        seen: dict[str, int] = {}
        clean_cols: list[str] = []
        for col in raw_cols:
            base = self._sanitize_col(col) or "col"
            if base in seen:
                seen[base] += 1
                clean_cols.append(f"{base}_{seen[base]}")
            else:
                seen[base] = 0
                clean_cols.append(base)
        return clean_cols

    def _materialize_df(self, df: pd.DataFrame, table_name: str, tmp_view: str) -> str:
        df.columns = self._dedupe_columns(list(df.columns))
        safe_table = self._sanitize_col(table_name) or "imported_table"
        self.con.register(tmp_view, df)
        try:
            self.con.execute(f'CREATE OR REPLACE TABLE "{safe_table}" AS SELECT * FROM {tmp_view}')
        finally:
            self.con.unregister(tmp_view)
        return safe_table

    def load_csv(self, file_path: str | Path, table_name: str = "client_metrics") -> None:
        df = pd.read_csv(file_path)
        self._materialize_df(df, table_name, "tmp_csv_df")

    def load_excel(self, file_path: str | Path, table_name: str = "excel_records") -> list[str]:
        sheets = pd.read_excel(file_path, sheet_name=None)
        loaded: list[str] = []
        base_prefix = self._sanitize_col(table_name) or "excel"
        for sheet_name, df in sheets.items():
            if df.empty:
                continue
            target_name = base_prefix if len(sheets) == 1 else f"{base_prefix}_{self._sanitize_col(sheet_name)}"
            saved = self._materialize_df(df, target_name, "tmp_excel_df")
            loaded.append(saved)
        return loaded

    def load_sqlite(self, db_path: str | Path) -> list[str]:
        path = Path(db_path)
        if not path.exists():
            raise FileNotFoundError(f"SQLite database not found: {path}")

        loaded: list[str] = []
        with sqlite3.connect(path) as sconn:
            cur = sconn.cursor()
            tables = [
                row[0]
                for row in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            for tbl in tables:
                escaped_src = tbl.replace('"', '""')
                rows = cur.execute(f'SELECT * FROM "{escaped_src}"').fetchall()
                raw_cols = [desc[0] for desc in (cur.description or [])]
                df = pd.DataFrame(rows, columns=raw_cols)
                safe_name = self._materialize_df(df, tbl, "tmp_sq_df")
                loaded.append(safe_name)
        return loaded

    def load_xml(self, file_path: str | Path, table_name: str = "xml_records") -> None:
        df = pd.read_xml(file_path)
        self._materialize_df(df, table_name, "tmp_xml_df")

    def load_pptx(self, file_path: str | Path, table_name: str = "pptx_tables") -> None:
        prs = Presentation(str(file_path))
        frames = []
        for slide_idx, slide in enumerate(prs.slides, start=1):
            for shape in slide.shapes:
                if shape.has_table:
                    rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    if len(rows) > 1:
                        df = pd.DataFrame(rows[1:], columns=rows[0])
                        df["source_slide"] = slide_idx
                        frames.append(df)
        if frames:
            combined = pd.concat(frames, ignore_index=True)
            self._materialize_df(combined, table_name, "tmp_pptx_df")

    def attach_postgres(self, pg_url: str) -> None:
        self.con.execute("INSTALL postgres; LOAD postgres;")
        self.con.execute(f"ATTACH '{pg_url}' AS pg_db (TYPE POSTGRES, READ_ONLY);")

    def attach_mysql(self, mysql_url: str) -> None:
        self.con.execute("INSTALL mysql; LOAD mysql;")
        self.con.execute(f"ATTACH '{mysql_url}' AS mysql_db (TYPE MYSQL, READ_ONLY);")

    def export_bi_tables(self, output_dir: str | Path = "data/bi_exports", fmt: str = "parquet") -> list[Path]:
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        exported: list[Path] = []
        tables = [row[0] for row in self.con.execute("SHOW TABLES").fetchall()]
        for tbl in tables:
            target = out_path / f"{tbl}.{fmt}"
            escaped_path = target.as_posix().replace("'", "''")
            if fmt == "csv":
                self.con.execute(f'COPY "{tbl}" TO \'{escaped_path}\' (HEADER, DELIMITER \',\');')
            else:
                self.con.execute(f'COPY "{tbl}" TO \'{escaped_path}\' (FORMAT PARQUET);')
            exported.append(target)
        return exported

    def get_schema_summary(self) -> str:
        tables = self.con.execute("SHOW TABLES").fetchall()
        lines = []
        for (tbl,) in tables:
            cols = self.con.execute(f'DESCRIBE "{tbl}"').fetchall()
            col_str = ", ".join(f"{c[0]} ({c[1]})" for c in cols)
            sample = self.con.execute(f'SELECT * FROM "{tbl}" LIMIT 2').df().to_dict(orient="records")
            lines.append(f"Table `{tbl}`: {col_str}\nSample rows: {sample}")
        return "\n\n".join(lines)

    def profile_hygiene(self, table_name: str) -> dict:
        safe_table = self._sanitize_col(table_name)
        df = self.con.execute(f'SELECT * FROM "{safe_table}"').df()
        total_rows = len(df)
        if total_rows == 0:
            return {"score": 100, "issues": [], "fix_sql": ""}

        issues = []
        fix_statements = []
        penalty = 0

        dup_count = int(df.duplicated().sum())
        if dup_count > 0:
            penalty += min(25, dup_count * 5)
            issues.append(f"Found {dup_count} exact duplicate rows in {safe_table}.")
            fix_statements.append(f'CREATE TABLE "{safe_table}_clean" AS SELECT DISTINCT * FROM "{safe_table}";')

        for col in df.columns:
            null_count = int(df[col].isna().sum())
            if null_count > 0:
                penalty += min(10, int((null_count / total_rows) * 20))
                issues.append(f"Column `{col}` has {null_count}/{total_rows} null values.")

            if pd.api.types.is_string_dtype(df[col]) or df[col].dtype == object:
                sample_vals = df[col].dropna().astype(str).tolist()
                if any(re.search(r"[£$€¥]", v) for v in sample_vals):
                    penalty += 10
                    issues.append(f"Column `{col}` contains currency symbols stored as text. Use clean_num({col}).")
                    fix_statements.append(
                        f'ALTER TABLE "{safe_table}" ADD COLUMN {col}_num DOUBLE; '
                        f'UPDATE "{safe_table}" SET {col}_num = clean_num({col});'
                    )
                elif any(re.search(r"\d{2}[-/]\d{2}[-/]\d{4}", v) for v in sample_vals):
                    penalty += 10
                    issues.append(f"Column `{col}` contains mixed date formats. Use clean_date({col}).")
                    fix_statements.append(
                        f'ALTER TABLE "{safe_table}" ADD COLUMN {col}_iso DATE; '
                        f'UPDATE "{safe_table}" SET {col}_iso = clean_date({col});'
                    )

        score = max(0, 100 - penalty)
        return {
            "table": safe_table,
            "score": score,
            "issues": issues,
            "fix_sql": "\n".join(fix_statements),
        }

    def execute_readonly(self, sql: str) -> pd.DataFrame:
        return self.con.execute(sql).df()
