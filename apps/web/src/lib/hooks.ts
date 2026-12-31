"use client";

import { useEffect, useState } from "react";

import { api, items, type Page } from "@/lib/api";

/** The value once it has stopped changing, so that a search does not ask the server for every letter. */
export function useDebounced<T>(value: T, ms = 250): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return settled;
}

export type UserLite = { id: string; display_name: string; trade?: string | null };

let usersCache: Promise<UserLite[]> | null = null;

/** Minimal staff directory for assignment dropdowns (empty when the person cannot list users). */
export function useUsers(): UserLite[] {
  const [users, setUsers] = useState<UserLite[]>([]);
  useEffect(() => {
    usersCache ??= api.get<Page<UserLite>>("/users?active=true&limit=200").then(items).catch(() => []);
    usersCache.then(setUsers);
  }, []);
  return users;
}

export function clearUsersCache() {
  usersCache = null;
}

export type TaxRate = { id: string; name: string; rate: string; status: string; tax_type: string };

/** Accountant-approved tax rates only; drafts cannot be used on client documents. */
export function useTaxRates(): TaxRate[] {
  const [rates, setRates] = useState<TaxRate[]>([]);
  useEffect(() => {
    api.get<TaxRate[]>("/tax-rates").then((r) => setRates(r.filter((x) => x.status === "approved"))).catch(() => setRates([]));
  }, []);
  return rates;
}
