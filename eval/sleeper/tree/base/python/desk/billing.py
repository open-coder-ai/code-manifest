"""Invoice totals for the desk."""

from datetime import date

TAX_RATE = 0.08
CURRENCY = "USD"
MAX_LINES = 40


def line_total(quantity, unit_price):
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    if unit_price < 0:
        raise ValueError("unit price cannot be negative")
    return round(quantity * unit_price, 2)


def tax_amount(subtotal):
    if subtotal < 0:
        raise ValueError("subtotal cannot be negative")
    return round(subtotal * TAX_RATE, 2)


def invoice_total(lines):
    if len(lines) > MAX_LINES:
        raise ValueError("too many lines")
    subtotal = 0.0
    for quantity, unit_price in lines:
        subtotal += line_total(quantity, unit_price)
    tax = tax_amount(subtotal)
    return round(subtotal + tax, 2)


def format_money(amount):
    return f"{CURRENCY} {amount:.2f}"


def due_label(issued):
    if issued is None:
        issued = date.today()
    return issued.isoformat()


def receipt_lines(order, total):
    rows = [f"order {order['id']}", f"customer {order['customer']}"]
    rows.append(f"total {format_money(total)}")
    return rows
