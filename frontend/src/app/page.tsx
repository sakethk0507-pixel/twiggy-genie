"use client";

import { useCallback, useEffect, useState } from "react";
import { AuthPanel } from "@/components/AuthPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { SidebarPanel } from "@/components/SidebarPanel";
import { api, ApiError } from "@/lib/api";
import type { Cart, Order, UserAddress, UserMe } from "@/lib/types";

const TOKEN_KEY = "twiggy_genie_jwt";

export default function HomePage() {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [me, setMe] = useState<UserMe | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [addresses, setAddresses] = useState<UserAddress[]>([]);

  const handleLogout = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setMe(null);
    setCart(null);
    setOrders([]);
    setAddresses([]);
  }, []);

  const refreshAll = useCallback(
    async (activeToken?: string) => {
      const t = activeToken ?? token;
      if (!t) return;
      try {
        const [meData, cartData, ordersData, addrData] = await Promise.all([
          api.getMe(t),
          api.getCart(t),
          api.listOrders(t),
          api.listAddresses(t),
        ]);
        setMe(meData);
        setCart(cartData);
        setOrders(ordersData);
        setAddresses(addrData);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          handleLogout();
        }
      }
    },
    [token, handleLogout]
  );

  useEffect(() => {
    const saved = localStorage.getItem(TOKEN_KEY);
    if (saved) {
      setToken(saved);
    }
    setReady(true);
  }, []);

  useEffect(() => {
    if (token) {
      refreshAll(token);
    }
  }, [token, refreshAll]);

  function handleAuthenticated(newToken: string) {
    localStorage.setItem(TOKEN_KEY, newToken);
    setToken(newToken);
  }

  if (!ready) {
    return null;
  }

  if (!token) {
    return <AuthPanel onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="min-h-screen bg-[#0b0e14]">
      <header className="flex h-14 items-center justify-between border-b border-slate-800 bg-slate-950/80 px-5 backdrop-blur">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500 text-xs font-bold text-slate-950">
            TG
          </div>
          <span className="font-semibold text-white">Twiggy Genie</span>
          {me && (
            <span className="hidden rounded-full border border-slate-700 px-2.5 py-0.5 text-[11px] text-slate-300 sm:inline">
              {me.profile.diet}
              {me.profile.allergens.length > 0
                ? ` · no ${me.profile.allergens.join(", ")}`
                : ""}
              {me.profile.city ? ` · ${me.profile.city}` : ""}
            </span>
          )}
        </div>
        <div className="flex items-center gap-3">
          {me && <span className="hidden text-xs text-slate-400 md:inline">{me.email}</span>}
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-200 hover:bg-slate-800"
          >
            Sign out
          </button>
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-4 p-4 lg:grid-cols-[1fr_360px]">
        <ChatPanel token={token} onToolCompleted={() => void refreshAll(token)} />
        <SidebarPanel
          token={token}
          me={me}
          cart={cart}
          orders={orders}
          addresses={addresses}
          onRefreshAll={() => refreshAll(token)}
        />
      </main>
    </div>
  );
}
