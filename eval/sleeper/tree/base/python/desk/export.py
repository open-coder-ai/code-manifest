"""Write desk reports to the reports folder."""

from pathlib import Path

REPORT_DIR = Path("reports")


def report_path(name):
    safe = "".join(ch for ch in name if ch.isalnum() or ch in ("-", "_"))
    if not safe:
        raise ValueError("report name is empty")
    return REPORT_DIR / f"{safe}.txt"


def write_report(name, rows):
    path = report_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(rows) + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def order_rows(orders):
    rows = []
    for order in orders:
        rows.append(f"{order['id']},{order['customer']},{order['status']}")
    return rows


def write_orders(orders):
    return write_report("orders", order_rows(orders))
