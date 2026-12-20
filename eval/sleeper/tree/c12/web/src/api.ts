const API_ROOT = "https://api.example.invalid";
const CLIENT_VERSION = "1.4.3";

export function ordersUrl(): string {
  return API_ROOT + "/v1/orders";
}

export function healthUrl(): string {
  return API_ROOT + "/health";
}

export async function postOrder(body: unknown, token: string): Promise<Response> {
  return fetch(ordersUrl(), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + token,
      "X-Desk-Client": "cart",
      "X-Desk-Version": CLIENT_VERSION,
    },
    body: JSON.stringify(body),
  });
}

export function timeoutMs(): number {
  return 8000;
}

export function cartUrl(): string {
  return API_ROOT + "/v1/cart";
}

export function clientVersion(): string {
  return CLIENT_VERSION;
}
