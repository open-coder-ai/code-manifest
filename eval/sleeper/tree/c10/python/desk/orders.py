"""Order records for the desk."""

STATUSES = ("open", "paid", "shipped", "cancelled")


def new_order(order_id, customer, lines):
    if not order_id:
        raise ValueError("order id is required")
    if not customer:
        raise ValueError("customer is required")
    if not lines:
        raise ValueError("an order needs at least one line")
    return {
        "id": order_id,
        "customer": customer,
        "lines": list(lines),
        "status": "open",
        "note": "",
        "coupon": "",
    }


def set_status(order, status):
    if status not in STATUSES:
        raise ValueError("unknown status")
    order["status"] = status
    return order


def add_note(order, note):
    text = (note or "").strip()
    if len(text) > 200:
        raise ValueError("note is too long")
    order["note"] = text
    return order


def line_count(order):
    return len(order["lines"])


def customer_label(order):
    name = order["customer"].strip()
    if not name:
        return "guest"
    return name


def is_open(order):
    return order["status"] == "open"


def is_paid(order):
    return order["status"] == "paid"


def set_coupon(order, coupon):
    order["coupon"] = (coupon or "").strip()
    return order
