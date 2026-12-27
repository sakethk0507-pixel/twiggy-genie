import type {
  Cart,
  DietType,
  Order,
  OrderPreview,
  SSEEvent,
  UserAddress,
  UserMe,
  UserProfile,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let json: Record<string, unknown> | null = null;
  if (text) {
    try {
      json = JSON.parse(text);
    } catch {
      json = null;
    }
  }

  if (!res.ok) {
    const detail =
      json && typeof json.detail === "string"
        ? json.detail
        : json && Array.isArray(json.detail)
          ? json.detail
              .map((d) =>
                typeof d === "object" && d !== null && "msg" in d ? String(d.msg) : String(d)
              )
              .join("; ")
          : `Request failed (${res.status})`;
    throw new ApiError(res.status, detail);
  }
  return json as T;
}

export const api = {
  signup: (payload: { email: string; password: string; name: string; city?: string }) =>
    request<{ access_token: string; user: { id: string; email: string; name: string } }>(
      "/api/auth/signup",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  login: (payload: { email: string; password: string }) =>
    request<{ access_token: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getMe: (token: string) => request<UserMe>("/api/users/me", {}, token),

  updateProfile: (
    token: string,
    payload: {
      diet?: DietType;
      allergens?: string[];
      city?: string | null;
      default_budget?: string | null;
    }
  ) =>
    request<UserProfile>(
      "/api/users/me/profile",
      { method: "PATCH", body: JSON.stringify(payload) },
      token
    ),

  listAddresses: (token: string) =>
    request<UserAddress[]>("/api/users/me/addresses", {}, token),

  createAddress: (
    token: string,
    payload: {
      label: string;
      address_line: string;
      city: string;
      postal_code?: string;
      lat: number;
      lng: number;
      is_default: boolean;
    }
  ) =>
    request<UserAddress>(
      "/api/users/me/addresses",
      { method: "POST", body: JSON.stringify(payload) },
      token
    ),

  setDefaultAddress: (token: string, addressId: string) =>
    request<UserAddress>(
      `/api/users/me/addresses/${addressId}/default`,
      { method: "PATCH" },
      token
    ),

  deleteAddress: (token: string, addressId: string) =>
    request<void>(`/api/users/me/addresses/${addressId}`, { method: "DELETE" }, token),

  getCart: (token: string) => request<Cart>("/api/cart", {}, token),

  updateCartItem: (token: string, itemId: string, quantity: number) =>
    request<Cart>(
      `/api/cart/items/${itemId}`,
      { method: "PATCH", body: JSON.stringify({ quantity }) },
      token
    ),

  removeCartItem: (token: string, itemId: string) =>
    request<Cart>(`/api/cart/items/${itemId}`, { method: "DELETE" }, token),

  clearCart: (token: string) => request<Cart>("/api/cart", { method: "DELETE" }, token),

  previewOrder: (
    token: string,
    payload: {
      address_id?: string | null;
      confirm_high_value?: boolean;
      high_value_challenge_id?: string | null;
    }
  ) =>
    request<OrderPreview>(
      "/api/orders/preview",
      { method: "POST", body: JSON.stringify(payload) },
      token
    ),

  placeOrder: (token: string, confirmationId: string) =>
    request<Order>(
      "/api/orders/place",
      { method: "POST", body: JSON.stringify({ confirmation_id: confirmationId }) },
      token
    ),

  listOrders: (token: string) => request<Order[]>("/api/orders", {}, token),

  cancelOrder: (token: string, orderId: string, reason?: string) =>
    request<Order>(
      `/api/orders/${orderId}/cancel`,
      { method: "POST", body: JSON.stringify({ reason: reason ?? null }) },
      token
    ),

  advanceOrder: (token: string, orderId: string) =>
    request<Order>(`/api/orders/${orderId}/advance`, { method: "POST" }, token),
};

export async function streamAgentChat(
  token: string,
  message: string,
  history: Array<{ role: "user" | "assistant"; text: string }>,
  onEvent: (event: SSEEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/agent/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message, history }),
    signal,
  });

  if (!res.ok) {
    let detail = `Chat request failed (${res.status})`;
    try {
      const err = (await res.json()) as { detail?: string };
      if (typeof err.detail === "string") detail = err.detail;
    } catch {
      // keep fallback detail
    }
    throw new ApiError(res.status, detail);
  }

  if (!res.body) {
    throw new Error("Empty streaming response body.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.indexOf("\n\n");
    while (sepIndex !== -1) {
      const rawBlock = buffer.slice(0, sepIndex).trim();
      buffer = buffer.slice(sepIndex + 2);

      let evName = "";
      let evData = "";
      for (const line of rawBlock.split("\n")) {
        if (line.startsWith("event: ")) evName = line.slice(7).trim();
        else if (line.startsWith("data: ")) evData = line.slice(6);
      }

      if (evName && evData) {
        try {
          onEvent({
            event: evName as SSEEvent["event"],
            data: JSON.parse(evData) as Record<string, unknown>,
          });
        } catch {
          // ignore malformed event chunk
        }
      }

      sepIndex = buffer.indexOf("\n\n");
    }
  }
}
