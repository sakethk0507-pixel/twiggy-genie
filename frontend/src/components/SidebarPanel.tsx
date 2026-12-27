"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import {
  ALL_DIETS,
  SUPPORTED_ALLERGENS,
  type Cart,
  type DietType,
  type Order,
  type OrderPreview,
  type UserAddress,
  type UserMe,
} from "@/lib/types";

interface SidebarPanelProps {
  token: string;
  me: UserMe | null;
  cart: Cart | null;
  orders: Order[];
  addresses: UserAddress[];
  onRefreshAll: () => Promise<void>;
}

const CITY_PRESETS: Record<string, { lat: number; lng: number }> = {
  Bengaluru: { lat: 12.9716, lng: 77.5946 },
  Mumbai: { lat: 19.076, lng: 72.8777 },
  Delhi: { lat: 28.6139, lng: 77.209 },
  Hyderabad: { lat: 17.385, lng: 78.4867 },
  Chennai: { lat: 13.0827, lng: 80.2707 },
  Pune: { lat: 18.5204, lng: 73.8567 },
};

const STATUS_BADGE: Record<string, string> = {
  PLACED: "bg-sky-500/20 text-sky-300 border-sky-500/30",
  ACCEPTED: "bg-indigo-500/20 text-indigo-300 border-indigo-500/30",
  PREPARING: "bg-amber-500/20 text-amber-300 border-amber-500/30",
  OUT_FOR_DELIVERY: "bg-purple-500/20 text-purple-300 border-purple-500/30",
  DELIVERED: "bg-emerald-500/20 text-emerald-300 border-emerald-500/30",
  CANCELLED: "bg-red-500/20 text-red-300 border-red-500/30",
};

export function SidebarPanel({
  token,
  me,
  cart,
  orders,
  addresses,
  onRefreshAll,
}: SidebarPanelProps) {
  const [tab, setTab] = useState<"cart" | "orders" | "profile">("cart");
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Profile form state initialized on demand from me.profile
  const [diet, setDiet] = useState<DietType>(me?.profile.diet ?? "veg");
  const [allergens, setAllergens] = useState<string[]>(me?.profile.allergens ?? []);
  const [profileCity, setProfileCity] = useState(me?.profile.city ?? "");
  const [budget, setBudget] = useState(me?.profile.default_budget ?? "");

  // New address form
  const [addrLabel, setAddrLabel] = useState("Home");
  const [addrLine, setAddrLine] = useState("");
  const [addrCity, setAddrCity] = useState("Bengaluru");
  const [addrLat, setAddrLat] = useState("12.9716");
  const [addrLng, setAddrLng] = useState("77.5946");

  async function runAction(fn: () => Promise<void>, okMessage?: string) {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await fn();
      if (okMessage) setNotice(okMessage);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  function openProfileTab() {
    if (me) {
      setDiet(me.profile.diet);
      setAllergens([...me.profile.allergens]);
      setProfileCity(me.profile.city ?? "");
      setBudget(me.profile.default_budget ?? "");
    }
    setTab("profile");
  }

  return (
    <aside className="flex h-[calc(100vh-4rem)] flex-col rounded-2xl border border-slate-800 bg-slate-900/60">
      <div className="grid grid-cols-3 border-b border-slate-800 p-1.5 text-xs font-medium">
        <button
          type="button"
          onClick={() => setTab("cart")}
          className={`rounded-lg py-2 transition ${
            tab === "cart" ? "bg-amber-500 text-slate-950" : "text-slate-400 hover:text-white"
          }`}
        >
          Cart ({cart?.item_count ?? 0})
        </button>
        <button
          type="button"
          onClick={() => setTab("orders")}
          className={`rounded-lg py-2 transition ${
            tab === "orders" ? "bg-amber-500 text-slate-950" : "text-slate-400 hover:text-white"
          }`}
        >
          Orders ({orders.length})
        </button>
        <button
          type="button"
          onClick={openProfileTab}
          className={`rounded-lg py-2 transition ${
            tab === "profile" ? "bg-amber-500 text-slate-950" : "text-slate-400 hover:text-white"
          }`}
        >
          Profile
        </button>
      </div>

      {(error || notice) && (
        <div className="px-4 pt-3">
          {error && (
            <div className="rounded-lg border border-red-500/40 bg-red-950/50 px-3 py-2 text-xs text-red-200">
              {error}
            </div>
          )}
          {notice && (
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
              {notice}
            </div>
          )}
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-4 text-sm">
        {tab === "cart" && (
          <div className="space-y-4">
            {!cart || cart.items.length === 0 ? (
              <p className="py-12 text-center text-xs text-slate-400">
                Your cart is empty. Ask Genie to find dishes and add them!
              </p>
            ) : (
              <>
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="font-semibold text-white">
                        {cart.restaurant?.name ?? "Selected Restaurant"}
                      </p>
                      <p className="text-[11px] text-slate-400">
                        {cart.restaurant?.city} · v{cart.version}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        runAction(async () => {
                          await api.clearCart(token);
                          setPreview(null);
                          await onRefreshAll();
                        }, "Cart cleared.")
                      }
                      className="text-[11px] text-red-300 hover:underline"
                    >
                      Clear
                    </button>
                  </div>
                </div>

                <div className="space-y-2">
                  {cart.items.map((item) => (
                    <div
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3"
                    >
                      <div className="min-w-0">
                        <p className="truncate font-medium text-white">{item.name}</p>
                        <p className="text-[11px] text-slate-400">
                          ₹{item.unit_price} × {item.quantity} = ₹{item.line_total}
                        </p>
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            runAction(async () => {
                              setPreview(null);
                              if (item.quantity <= 1) {
                                await api.removeCartItem(token, item.id);
                              } else {
                                await api.updateCartItem(token, item.id, item.quantity - 1);
                              }
                              await onRefreshAll();
                            })
                          }
                          className="h-6 w-6 rounded bg-slate-800 text-xs hover:bg-slate-700"
                        >
                          −
                        </button>
                        <span className="w-5 text-center text-xs">{item.quantity}</span>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            runAction(async () => {
                              setPreview(null);
                              await api.updateCartItem(token, item.id, item.quantity + 1);
                              await onRefreshAll();
                            })
                          }
                          className="h-6 w-6 rounded bg-slate-800 text-xs hover:bg-slate-700"
                        >
                          +
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex items-center justify-between border-t border-slate-800 pt-3 text-xs">
                  <span className="text-slate-400">Subtotal</span>
                  <span className="font-semibold text-white">₹{cart.subtotal}</span>
                </div>

                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    runAction(async () => {
                      const p = await api.previewOrder(token, {});
                      setPreview(p);
                    })
                  }
                  className="w-full rounded-xl bg-amber-500 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
                >
                  Preview Order
                </button>

                {preview && (
                  <div className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-950/20 p-3 text-xs">
                    <div className="flex justify-between">
                      <span className="text-slate-300">Delivery fee</span>
                      <span>₹{preview.delivery_fee}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-slate-300">Tax</span>
                      <span>₹{preview.tax}</span>
                    </div>
                    <div className="flex justify-between border-t border-amber-500/30 pt-2 font-semibold text-white">
                      <span>Total</span>
                      <span>₹{preview.total_amount}</span>
                    </div>
                    <p className="text-[11px] text-slate-300">
                      ETA: ~{preview.estimated_eta_minutes} min ({preview.estimated_distance_km} km
                      Haversine estimate)
                    </p>
                    <p className="text-[11px] text-slate-400">
                      To: {preview.delivery_address.label} — {preview.delivery_address.address_line}
                    </p>

                    {preview.requires_high_value_confirmation &&
                    preview.high_value_challenge_id &&
                    !preview.confirmation_id ? (
                      <div className="space-y-2 pt-1">
                        <p className="rounded bg-amber-500/20 p-2 text-[11px] text-amber-200">
                          Order exceeds ₹{preview.high_value_threshold}. Explicit second
                          confirmation is required.
                        </p>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            runAction(async () => {
                              const p2 = await api.previewOrder(token, {
                                address_id: preview.delivery_address.id,
                                confirm_high_value: true,
                                high_value_challenge_id: preview.high_value_challenge_id,
                              });
                              setPreview(p2);
                            }, "High-value order reconfirmed.")
                          }
                          className="w-full rounded-lg bg-amber-500 py-2 font-semibold text-slate-950 hover:bg-amber-400"
                        >
                          Confirm High-Value Total (₹{preview.total_amount})
                        </button>
                      </div>
                    ) : preview.confirmation_id ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          runAction(async () => {
                            await api.placeOrder(token, preview.confirmation_id!);
                            setPreview(null);
                            await onRefreshAll();
                            setTab("orders");
                          }, "Order placed!")
                        }
                        className="w-full rounded-lg bg-emerald-500 py-2 font-semibold text-slate-950 hover:bg-emerald-400"
                      >
                        Place Order (₹{preview.total_amount})
                      </button>
                    ) : null}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {tab === "orders" && (
          <div className="space-y-3">
            {orders.length === 0 ? (
              <p className="py-12 text-center text-xs text-slate-400">No orders yet.</p>
            ) : (
              orders.map((order) => (
                <div
                  key={order.id}
                  className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="font-semibold text-white">{order.restaurant_name}</p>
                      <p className="text-[11px] text-slate-400">
                        ₹{order.total_amount} · ETA ~{order.eta_minutes} min
                      </p>
                    </div>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                        STATUS_BADGE[order.status] ?? "border-slate-700 text-slate-300"
                      }`}
                    >
                      {order.status}
                    </span>
                  </div>
                  <ul className="space-y-0.5 text-[11px] text-slate-300">
                    {order.items.map((it) => (
                      <li key={it.id}>
                        {it.quantity}× {it.dish_name_snapshot} (₹{it.line_total})
                      </li>
                    ))}
                  </ul>
                  <div className="flex gap-2 pt-1">
                    {(order.status === "PLACED" || order.status === "ACCEPTED") && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          runAction(async () => {
                            await api.cancelOrder(token, order.id, "Cancelled from Genie UI");
                            await onRefreshAll();
                          }, "Order cancelled.")
                        }
                        className="rounded-lg border border-red-500/40 px-2.5 py-1 text-[11px] text-red-300 hover:bg-red-950/50"
                      >
                        Cancel
                      </button>
                    )}
                    {order.status !== "DELIVERED" && order.status !== "CANCELLED" && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          runAction(async () => {
                            await api.advanceOrder(token, order.id);
                            await onRefreshAll();
                          }, "Order status advanced.")
                        }
                        className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                      >
                        Advance (dev)
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "profile" && (
          <div className="space-y-5 text-xs">
            <div className="space-y-3">
              <h3 className="font-semibold text-white">Dietary Profile</h3>
              <div>
                <label className="mb-1 block text-slate-400">Diet</label>
                <select
                  value={diet}
                  onChange={(e) => setDiet(e.target.value as DietType)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-white"
                >
                  {ALL_DIETS.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-slate-400">Allergens to avoid</label>
                <div className="flex flex-wrap gap-1.5">
                  {SUPPORTED_ALLERGENS.map((a) => {
                    const active = allergens.includes(a);
                    return (
                      <button
                        key={a}
                        type="button"
                        onClick={() =>
                          setAllergens((prev) =>
                            active ? prev.filter((x) => x !== a) : [...prev, a]
                          )
                        }
                        className={`rounded-full border px-2.5 py-1 text-[11px] transition ${
                          active
                            ? "border-red-400/60 bg-red-500/20 text-red-200"
                            : "border-slate-700 text-slate-400 hover:text-white"
                        }`}
                      >
                        {a}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-slate-400">City</label>
                  <input
                    value={profileCity}
                    onChange={(e) => setProfileCity(e.target.value)}
                    placeholder="Optional"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-slate-400">Budget (₹)</label>
                  <input
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="Optional"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-white"
                  />
                </div>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  runAction(async () => {
                    await api.updateProfile(token, {
                      diet,
                      allergens,
                      city: profileCity.trim() ? profileCity.trim() : null,
                      default_budget: budget.trim() ? budget.trim() : null,
                    });
                    await onRefreshAll();
                  }, "Profile updated.")
                }
                className="w-full rounded-lg bg-amber-500 py-2 font-semibold text-slate-950 hover:bg-amber-400"
              >
                Save profile
              </button>
            </div>

            <div className="space-y-3 border-t border-slate-800 pt-4">
              <h3 className="font-semibold text-white">Delivery Addresses</h3>
              {addresses.map((addr) => (
                <div
                  key={addr.id}
                  className="flex items-start justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5"
                >
                  <div>
                    <p className="font-medium text-white">
                      {addr.label}{" "}
                      {addr.is_default && (
                        <span className="ml-1 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] text-emerald-300">
                          default
                        </span>
                      )}
                    </p>
                    <p className="text-[11px] text-slate-400">
                      {addr.address_line}, {addr.city}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    {!addr.is_default && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          runAction(async () => {
                            await api.setDefaultAddress(token, addr.id);
                            await onRefreshAll();
                          })
                        }
                        className="text-[10px] text-amber-300 hover:underline"
                      >
                        Set default
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        runAction(async () => {
                          await api.deleteAddress(token, addr.id);
                          await onRefreshAll();
                        })
                      }
                      className="text-[10px] text-red-300 hover:underline"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  runAction(async () => {
                    await api.createAddress(token, {
                      label: addrLabel,
                      address_line: addrLine,
                      city: addrCity,
                      lat: Number(addrLat),
                      lng: Number(addrLng),
                      is_default: addresses.length === 0,
                    });
                    setAddrLine("");
                    await onRefreshAll();
                  }, "Address added.");
                }}
                className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/40 p-2.5"
              >
                <div className="grid grid-cols-2 gap-2">
                  <input
                    required
                    value={addrLabel}
                    onChange={(e) => setAddrLabel(e.target.value)}
                    placeholder="Label"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                  />
                  <select
                    value={addrCity}
                    onChange={(e) => {
                      const next = e.target.value;
                      setAddrCity(next);
                      const preset = CITY_PRESETS[next];
                      if (preset) {
                        setAddrLat(String(preset.lat));
                        setAddrLng(String(preset.lng));
                      }
                    }}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                  >
                    {Object.keys(CITY_PRESETS).map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  required
                  value={addrLine}
                  onChange={(e) => setAddrLine(e.target.value)}
                  placeholder="Street address"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                />
                <div className="grid grid-cols-2 gap-2">
                  <input
                    required
                    value={addrLat}
                    onChange={(e) => setAddrLat(e.target.value)}
                    placeholder="Lat"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                  />
                  <input
                    required
                    value={addrLng}
                    onChange={(e) => setAddrLng(e.target.value)}
                    placeholder="Lng"
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busy}
                  className="w-full rounded bg-slate-800 py-1.5 font-medium text-white hover:bg-slate-700"
                >
                  Add address
                </button>
              </form>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
