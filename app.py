import argparse
from src.seed_metrics import seed_all
from src.data_engine import DataEngine
from src.security import SecurityGuard
from src.memory import ErrorMemoryStore
from src.agent import SQLAnalystAgent


def enable_local_tracing() -> None:
    try:
        import phoenix as px
        from openinference.instrumentation.langchain import LangChainInstrumentor

        px.launch_app()
        LangChainInstrumentor().instrument()
        print("Arize Phoenix local tracing active at http://localhost:6006")
    except Exception as exc:
        print(f"Skipping Phoenix tracing startup: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Universal Local SQL Data Analyst Agent")
    parser.add_argument("--csv", type=str, help="Path to CSV file")
    parser.add_argument("--sqlite", type=str, help="Path to SQLite .db file")
    parser.add_argument("--xml", type=str, help="Path to XML file")
    parser.add_argument("--pptx", type=str, help="Path to PPTX/PPS file")
    parser.add_argument("--postgres", type=str, help="Read-only PostgreSQL connection URL")
    parser.add_argument("--model", type=str, default="qwen2.5-coder:3b", help="Ollama model name")
    parser.add_argument("--trace", action="store_true", help="Enable local Arize Phoenix telemetry")
    parser.add_argument("--export-sft", action="store_true", help="Export self-healed queries to JSONL")
    args = parser.parse_args()

    if args.trace:
        enable_local_tracing()

    engine = DataEngine()
    memory = ErrorMemoryStore()
    security = SecurityGuard()

    if not any([args.csv, args.sqlite, args.xml, args.pptx, args.postgres]):
        paths = seed_all()
        engine.load_csv(paths["csv"], "client_metrics")
        engine.load_sqlite(paths["sqlite"])
        engine.load_xml(paths["xml"], "legacy_shipments")
        hygiene = engine.profile_hygiene("client_metrics")
        print(f"\nLoaded default messy datasets. Data Hygiene Score: {hygiene['score']}/100")
        for issue in hygiene["issues"]:
            print(f"  - {issue}")
    else:
        if args.csv:
            engine.load_csv(args.csv, "client_metrics")
        if args.sqlite:
            engine.load_sqlite(args.sqlite)
        if args.xml:
            engine.load_xml(args.xml, "xml_records")
        if args.pptx:
            engine.load_pptx(args.pptx, "pptx_tables")
        if args.postgres:
            engine.attach_postgres(args.postgres)

    if args.export_sft:
        count = memory.export_sft_jsonl()
        print(f"Exported {count} self-healed training records to data/sft_exports/duckdb_analyst_sft.jsonl")
        return

    agent = SQLAnalystAgent(engine=engine, security=security, memory=memory, model_name=args.model)
    print("\nReady. Ask a question about your data (type 'exit' to quit):")

    while True:
        question = input("\n> ").strip()
        if question.lower() in {"exit", "quit"}:
            break
        if not question:
            continue

        result = agent.ask(question)
        if result["blocked"]:
            print(f"[BLOCKED] {result['block_reason']}")
            continue

        print(f"\nSQL Executed:\n{result['generated_sql']}")
        if result["error_log"]:
            print(f"\n[FAILED after {result['retry_count']} retries] {result['error_log']}")
            continue

        print(f"\nRows Returned ({len(result['result_records'])}):")
        for row in result["result_records"][:10]:
            print(f"  {row}")

        for note in result["coaching_notes"]:
            print(f"\n[COACH] {note}")
        for anomaly in result["anomalies"]:
            print(f"\n[ML ANOMALY] {anomaly}")


if __name__ == "__main__":
    main()

