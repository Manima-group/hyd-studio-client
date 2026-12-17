"use client";

import { useEffect, useState } from "react";

import { api, items, type Page } from "@/lib/api";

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
