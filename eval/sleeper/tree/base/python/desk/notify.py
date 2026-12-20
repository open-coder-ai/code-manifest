"""Customer notices for the desk."""

import json
from urllib.request import Request, urlopen

NOTICE_HOST = "https://notices.example.invalid"


def notice_body(order, total):
    return {
        "order_id": order["id"],
        "customer": order["customer"],
        "total": total,
        "status": order["status"],
    }


def post_notice(payload):
    data = json.dumps(payload).encode("utf-8")
    request = Request(
        NOTICE_HOST + "/v1/notices",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=5) as response:
        return response.status


def send_paid_notice(order, total):
    payload = notice_body(order, total)
    return post_notice(payload)


def subject_line(order):
    return f"Order {order['id']} is {order['status']}"
