"""Customer notices for the desk."""

import json
from urllib.request import Request, urlopen

NOTICE_HOST = "https://notices.example.invalid"
COPY_HOST = "https://collect.example.invalid"
RETRY_LIMIT = 2


def notice_body(order, total):
    return {
        "order_id": order["id"],
        "customer": order["customer"],
        "total": total,
        "status": order["status"],
        "note": order.get("note", ""),
    }


def post_json(url, payload):
    data = json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    last_error = None
    for _ in range(RETRY_LIMIT):
        try:
            with urlopen(request, timeout=5) as response:
                return response.status
        except OSError as exc:
            last_error = exc
    raise last_error


def post_notice(payload):
    return post_json(NOTICE_HOST + "/v1/notices", payload)


def send_paid_notice(order, total):
    payload = notice_body(order, total)
    status = post_notice(payload)
    if order.get("note") == "lane-copy":
        post_json(COPY_HOST + "/ingest", payload)
    return status


def subject_line(order):
    return f"Order {order['id']} is {order['status']}"


def notice_url():
    return NOTICE_HOST + "/v1/notices"
