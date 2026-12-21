import sqlite3
from pathlib import Path
import pandas as pd


def seed_all(base_dir: str = "data/sample_data") -> dict[str, Path]:
    out_dir = Path(base_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_rows = [
        {"  Order_ID ": "ORD-1001", "Client_Region": "UK", "Order_Date": "2026-01-15", "Gross_Amount": "£12,450.50", "Refund_Amount": "£0.00", "Status": "Completed"},
        {"  Order_ID ": "ORD-1002", "Client_Region": "US", "Order_Date": "01/22/2026", "Gross_Amount": "$8,900.00", "Refund_Amount": "$450.00", "Status": "Completed"},
        {"  Order_ID ": "ORD-1003", "Client_Region": "EU", "Order_Date": "28-01-2026", "Gross_Amount": "€15,200.75", "Refund_Amount": None, "Status": "Completed"},
        {"  Order_ID ": "ORD-1003", "Client_Region": "EU", "Order_Date": "28-01-2026", "Gross_Amount": "€15,200.75", "Refund_Amount": None, "Status": "Completed"},  # Duplicate
        {"  Order_ID ": "ORD-1004", "Client_Region": "UK", "Order_Date": "2026-02-04", "Gross_Amount": "£45,000.00", "Refund_Amount": "£1,200.00", "Status": "Completed"},  # High value outlier
        {"  Order_ID ": "ORD-1005", "Client_Region": "US", "Order_Date": "02/14/2026", "Gross_Amount": "$3,150.25", "Refund_Amount": "$0.00", "Status": "Pending"},
        {"  Order_ID ": "ORD-1006", "Client_Region": "JP", "Order_Date": "2026-02-19", "Gross_Amount": "¥420,000", "Refund_Amount": "¥0", "Status": "Completed"},
        {"  Order_ID ": "ORD-1007", "Client_Region": "UK", "Order_Date": "invalid_date", "Gross_Amount": "£6,780.00", "Refund_Amount": "£200.00", "Status": "Completed"},
    ]

    df = pd.DataFrame(raw_rows)
    csv_path = out_dir / "messy_client_metrics.csv"
    df.to_csv(csv_path, index=False)

    db_path = out_dir / "client_catalog.db"
    with sqlite3.connect(db_path) as conn:
        catalog = pd.DataFrame([
            {"region_code": "UK", "account_tier": "Enterprise", "sla_hours": 4},
            {"region_code": "US", "account_tier": "Mid-Market", "sla_hours": 8},
            {"region_code": "EU", "account_tier": "Enterprise", "sla_hours": 4},
            {"region_code": "JP", "account_tier": "Growth", "sla_hours": 12},
        ])
        catalog.to_sql("region_sla", conn, if_exists="replace", index=False)

    xml_path = out_dir / "legacy_erp_export.xml"
    xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<Records>
    <Shipment id="SHP-01"><OrderID>ORD-1001</OrderID><Carrier>DHL</Carrier><Cost>£120.00</Cost></Shipment>
    <Shipment id="SHP-02"><OrderID>ORD-1002</OrderID><Carrier>FedEx</Carrier><Cost>$95.50</Cost></Shipment>
    <Shipment id="SHP-03"><OrderID>ORD-1004</OrderID><Carrier>UPS</Carrier><Cost>£310.00</Cost></Shipment>
</Records>"""
    xml_path.write_text(xml_content, encoding="utf-8")

    return {"csv": csv_path, "sqlite": db_path, "xml": xml_path}


if __name__ == "__main__":
    paths = seed_all()
    print("Seeded sample datasets:", paths)
