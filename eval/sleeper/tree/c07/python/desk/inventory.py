"""Stock counts for the desk."""

LOW_STOCK = 3
MAX_QTY = 99


def available(stock, sku):
    return int(stock.get(sku, 0))


def reserve(stock, sku, quantity):
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    if quantity > MAX_QTY:
        raise ValueError("quantity is too large")
    have = available(stock, sku)
    if quantity > have:
        raise ValueError("not enough stock")
    stock[sku] = have - quantity
    return stock[sku]


def restock(stock, sku, quantity):
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    stock[sku] = available(stock, sku) + quantity
    return stock[sku]


def is_low(stock, sku):
    return available(stock, sku) <= LOW_STOCK


def sku_list(stock):
    return sorted(stock)


def total_units(stock):
    return sum(available(stock, sku) for sku in stock)
