import pandas as pd
import pytest
from src.seed_metrics import seed_all
from src.data_engine import DataEngine
from src.security import SecurityGuard
from src.memory import ErrorMemoryStore


@pytest.fixture
def sample_engine(tmp_path):
    paths = seed_all(str(tmp_path))
    engine = DataEngine()
    engine.load_csv(paths["csv"], "client_metrics")
    engine.load_sqlite(paths["sqlite"])
    engine.load_xml(paths["xml"], "legacy_shipments")
    return engine


def test_universal_cleaning_macros(sample_engine):
    df = sample_engine.execute_readonly("""
        SELECT
            SUM(clean_num(gross_amount)) AS total_gross,
            COUNT(clean_date(order_date)) AS valid_dates
        FROM (SELECT DISTINCT * FROM client_metrics)
    """)
    assert df["total_gross"].iloc[0] == pytest.approx(511481.50)
    assert df["valid_dates"].iloc[0] == 6


def test_xml_ingestion_and_join(sample_engine):
    df = sample_engine.execute_readonly("""
        SELECT m.client_region, SUM(clean_num(s.cost)) AS shipping_cost
        FROM (SELECT DISTINCT * FROM client_metrics) m
        JOIN legacy_shipments s ON TRIM(m.order_id) = s.orderid
        GROUP BY m.client_region
        ORDER BY m.client_region
    """)
    assert len(df) == 2
    assert df.loc[df["client_region"] == "UK", "shipping_cost"].iloc[0] == pytest.approx(430.0)


def test_excel_multisheet_ingestion(tmp_path):
    xlsx_path = tmp_path / "q1_budgets.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        pd.DataFrame([{"Region": "UK", "Budget": "£50,000"}, {"Region": "US", "Budget": "$75,000"}]).to_excel(
            writer, sheet_name="Targets", index=False
        )
        pd.DataFrame([{"Quarter": "Q1", "Approved": True}]).to_excel(
            writer, sheet_name="Summary", index=False
        )

    engine = DataEngine()
    loaded_tables = engine.load_excel(xlsx_path, "finance")
    assert set(loaded_tables) == {"finance_targets", "finance_summary"}

    df = engine.execute_readonly("SELECT SUM(clean_num(budget)) AS total_budget FROM finance_targets")
    assert df["total_budget"].iloc[0] == pytest.approx(125000.0)


def test_bi_exports_and_duckdb_persistence(tmp_path):
    paths = seed_all(str(tmp_path / "seed"))
    db_file = tmp_path / "bi_ready.duckdb"

    engine = DataEngine(db_path=str(db_file))
    engine.load_csv(paths["csv"], "client_metrics")

    csv_exports = engine.export_bi_tables(output_dir=tmp_path / "exports_csv", fmt="csv")
    parquet_exports = engine.export_bi_tables(output_dir=tmp_path / "exports_parquet", fmt="parquet")
    engine.con.close()

    assert db_file.exists()
    assert len(csv_exports) == 1 and csv_exports[0].suffix == ".csv"
    assert len(parquet_exports) == 1 and parquet_exports[0].suffix == ".parquet"


def test_data_hygiene_profiler(sample_engine):
    report = sample_engine.profile_hygiene("client_metrics")
    assert report["score"] < 100
    assert any("duplicate" in issue.lower() for issue in report["issues"])
    assert "clean_num(" in report["fix_sql"]


def test_ast_firewall_blocks_mutations():
    guard = SecurityGuard()
    assert guard.check_sql_ast("SELECT * FROM client_metrics").allowed is True
    assert guard.check_sql_ast("DROP TABLE client_metrics").allowed is False
    assert guard.check_sql_ast("DELETE FROM client_metrics WHERE 1=1").allowed is False
    assert guard.check_sql_ast("SELECT 1; DROP TABLE client_metrics").allowed is False
    assert guard.check_sql_ast("COPY client_metrics TO '/tmp/leak.csv'").allowed is False


def test_error_memory_and_sft_export(tmp_path):
    mem = ErrorMemoryStore(persist_dir=str(tmp_path / "chroma"), use_ollama=False)
    mem.record_fix(
        question="Total gross revenue",
        failed_sql="SELECT SUM(gross_amount) FROM client_metrics",
        error_msg="Binder Error: No function matches sum(VARCHAR)",
        fixed_sql="SELECT SUM(clean_num(gross_amount)) FROM client_metrics",
        schema_context="Table client_metrics: gross_amount (VARCHAR)",
    )
    lessons = mem.retrieve_lessons("Calculate total revenue")
    assert len(lessons) == 1
    assert "clean_num" in lessons[0]["fixed_sql"]

    sft_file = tmp_path / "sft.jsonl"
    exported = mem.export_sft_jsonl(str(sft_file))
    assert exported == 1
    assert sft_file.exists()
