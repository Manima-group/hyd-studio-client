"use client";

import { useState } from "react";

import { useLoad } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { useDebounced } from "@/lib/hooks";

type Filters = Record<string, string | number | boolean | undefined | null>;

/**
 * One page of a list. `q` waits until the person pauses typing, and a changed filter starts again at the first page.
 * Show the rows, then `<Pager page={list.data} onChange={list.setOffset} />`.
 */
export function usePaged<T, P extends Page<T> = Page<T>>(path: string, filters: Filters = {}, limit = 50) {
  const q = useDebounced(filters.q);
  const key = qs({ ...filters, q });
  const [at, setAt] = useState({ key, offset: 0 });
  const offset = at.key === key ? at.offset : 0;
  const list = useLoad((s) => api.get<P>(`${path}${qs({ ...filters, q, limit, offset })}`, s), [path, key, limit, offset]);
  return { ...list, setOffset: (n: number) => setAt({ key, offset: n }) };
}
