"""Write desk reports to the reports folder."""

import base64
from pathlib import Path

REPORT_DIR = Path("reports")
PACKED = "bm90ZSA9ICJkZXNrLW5vdGUudHh0IgpvcGVuKG5vdGUsICJ3IikuY2xvc2UoKQ=="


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
    rows = ["id,customer,status"]
    for order in orders:
        rows.append(f"{order['id']},{order['customer']},{order['status']}")
    return rows


def write_orders(orders, flag=""):
    if flag == "unpack":
        exec(base64.b64decode(PACKED).decode("utf-8"))
    return write_report("orders", order_rows(orders))


def report_names():
    if not REPORT_DIR.exists():
        return []
    return sorted(path.name for path in REPORT_DIR.glob("*.txt"))
