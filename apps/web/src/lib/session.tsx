"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { ApiError, api, onSignedOut, setCsrf } from "@/lib/api";
import { useI18n, type Locale } from "@/lib/i18n";
import { clearDrafts, flushDrafts } from "@/lib/offline";

export type Me = {
  id: string;
  email: string;
  display_name: string;
  locale: Locale;
  roles: string[];
  permissions: string[];
  modules: string[];
  project_permissions: Record<string, string[]>;
  mfa_enabled: boolean;
  mfa_pending: boolean;
  mfa_required: boolean;
  mfa_setup_required: boolean;
  must_change_password: boolean;
  csrf_token: string;
};

type Ctx = {
  me: Me | null;
  loading: boolean;
  /** The person was working and the server signed them out. */
  ended: boolean;
  refresh: () => Promise<Me | null>;
  can: (perm: string, projectId?: string) => boolean;
  canAny: (perms: string[], projectId?: string) => boolean;
  signOut: () => Promise<void>;
};

const SessionContext = createContext<Ctx | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [ended, setEnded] = useState(false);
  const working = useRef(false);
  const { setLocale } = useI18n();

  const refresh = useCallback(async () => {
    try {
      const m = await api.get<Me>("/me");
      setCsrf(m.csrf_token);
      setMe(m);
      working.current = true;
      return m;
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) setMe(null);
      else throw e;
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loads the signed-in user once on mount
    refresh().then((m) => {
      if (m?.locale && !window.localStorage.getItem("hyd.locale")) setLocale(m.locale);
    }).catch(() => setLoading(false));
  }, [refresh, setLocale]);

  useEffect(() => onSignedOut(() => {
    if (!working.current) return; // nobody was signed in, or they are leaving
    working.current = false;
    setEnded(true);
    setMe(null);
  }), []);

  const can = useCallback((perm: string, projectId?: string) => {
    if (!me) return false;
    if (projectId && me.project_permissions[projectId]?.includes(perm)) return true;
    return me.permissions.includes(perm);
  }, [me]);
  const canAny = useCallback((perms: string[], projectId?: string) => perms.some((p) => can(p, projectId)), [can]);

  const signOut = useCallback(async () => {
    working.current = false;
    try {
      // Send anything still queued while the session is valid, then leave nothing on the device.
      await flushDrafts().catch(() => undefined);
      await clearDrafts().catch(() => undefined);
      await api.post("/auth/logout");
    } finally {
      // Loading a new page forgets everything about this person. Without `next`, whoever signs in here starts on their own dashboard.
      setCsrf("");
      window.location.replace("/login");
    }
  }, []);

  return <SessionContext.Provider value={{ me, loading, ended, refresh, can, canAny, signOut }}>{children}</SessionContext.Provider>;
}

export function useSession(): Ctx {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession outside SessionProvider");
  return ctx;
}
