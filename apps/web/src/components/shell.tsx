"use client";

import {
  Bell, BookOpen, Bug, Building2, CalendarCheck, ClipboardCheck, FileBarChart, FileText, Footprints, LayoutDashboard, ListChecks, LogOut, MapPin,
  Package, Receipt, Settings, ShieldCheck, Users, Wallet,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { usePageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { Count, Loading, useCurrentInView } from "@/components/ui";
import { api } from "@/lib/api";
import { LOCALES, useI18n, type Locale } from "@/lib/i18n";
import { flushDrafts, listDrafts } from "@/lib/offline";
import { PendingProvider, usePending } from "@/lib/pending";
import { useMenuItem } from "@/lib/menu";
import { useSession } from "@/lib/session";

type NavItem = { href: string; key: string; module: string; icon: typeof LayoutDashboard };

const NAV: NavItem[] = [
  { href: "/", key: "nav.dashboard", module: "dashboard", icon: LayoutDashboard },
  { href: "/enquiries", key: "nav.enquiries", module: "enquiries", icon: Users },
  { href: "/visits", key: "nav.visits", module: "site_visits", icon: Footprints },
  { href: "/quotations", key: "nav.quotations", module: "quotations", icon: FileText },
  { href: "/projects", key: "nav.projects", module: "projects", icon: Building2 },
  { href: "/my/tasks", key: "nav.my_tasks", module: "tasks", icon: ListChecks },
  { href: "/attendance", key: "nav.attendance", module: "attendance", icon: MapPin },
  { href: "/approvals", key: "nav.approvals", module: "approvals", icon: ClipboardCheck },
  { href: "/materials", key: "nav.materials", module: "materials", icon: Package },
  { href: "/bills", key: "nav.bills", module: "bills", icon: Receipt },
  { href: "/finance", key: "nav.finance", module: "payments", icon: Wallet },
  { href: "/service", key: "nav.service", module: "service", icon: CalendarCheck },
  { href: "/reports", key: "nav.reports", module: "reports", icon: FileBarChart },
  { href: "/people", key: "nav.people", module: "people", icon: ShieldCheck },
  { href: "/settings", key: "nav.settings", module: "settings", icon: Settings },
  { href: "/audit", key: "nav.audit", module: "audit", icon: BookOpen },
  { href: "/errors", key: "nav.errors", module: "audit", icon: Bug },
];

/** Whether somebody with these modules has a page at this address. Addresses outside the menu decide for themselves. */
export function inTheirMenu(modules: string[], path: string): boolean {
  const item = NAV.find((n) => n.href !== "/" && (path === n.href || path.startsWith(`${n.href}/`) || path.startsWith(`${n.href}?`)));
  return !item || modules.includes(item.module);
}

// The Docker build passes an empty value when no override is set.
const CREDIT = process.env.NEXT_PUBLIC_TECH_CREDIT || "Manima AI-Tech Solutions";

export function LanguageSelect({ className = "" }: { className?: string }) {
  const { locale, setLocale, t } = useI18n();
  return (
    <label className={`flex items-center gap-2 text-xs text-muted ${className}`}>
      <span>{t("common.language")}</span>
      <select value={locale} onChange={(e) => setLocale(e.target.value as Locale)}
        className="rounded-lg border border-[#dcded4] bg-white px-2 py-1.5 text-xs text-ink">
        {LOCALES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
      </select>
    </label>
  );
}

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`leading-none font-extrabold tracking-[-0.065em] ${compact ? "text-xl" : "px-2 pt-2 pb-3 text-[23px]"}`}>
      HYD<span className="text-brand">.</span> STUDIO
      {!compact ? <small className="mt-2 block text-[9.5px] font-medium tracking-[0.14em] text-[#c0c3b8]">INTERIOR OPERATIONS</small> : null}
    </div>
  );
}

function OfflineBar() {
  const { t } = useI18n();
  const toast = useToast();
  const [online, setOnline] = useState(true);
  const [pending, setPending] = useState(0);
  useEffect(() => {
    const refresh = () => listDrafts().then((d) => setPending(d.length)).catch(() => undefined);
    const goOnline = async () => {
      setOnline(true);
      const r = await flushDrafts().catch(() => ({ sent: 0, failed: 0 }));
      if (r.sent) toast.success(t("offline.synced", { n: r.sent }));
      if (r.failed) toast.warning(t("offline.sync_failed", { n: r.failed }));
      refresh();
    };
    // eslint-disable-next-line react-hooks/set-state-in-effect -- syncs with the browser's online status on mount
    setOnline(navigator.onLine);
    refresh();
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", () => setOnline(false));
    const id = setInterval(refresh, 15000);
    return () => { window.removeEventListener("online", goOnline); clearInterval(id); };
  }, [t, toast]);
  if (online && !pending) return null;
  return (
    <div className="notice rounded-none border-b border-[#f0dca0] text-center" role="status">
      {!online ? t("offline.banner") : null} {pending ? t("offline.pending", { n: pending }) : null}
    </div>
  );
}

function Nav({ items, active }: { items: NavItem[]; active: (href: string) => boolean }) {
  const { t } = useI18n();
  const { menu } = usePending();
  const strip = useCurrentInView<HTMLElement>("[aria-current=page]", items.find((i) => i.href !== "/" && active(i.href))?.href ?? "/");
  return (
    <nav ref={strip} aria-label={t("nav.main")} className="flex gap-1 overflow-x-auto pb-1 [scrollbar-width:thin] md:grid md:gap-[3px] md:overflow-x-visible md:overflow-y-auto md:pb-0">
      {items.map(({ href, key, module, icon: Icon }) => (
        <Link key={href} href={href} aria-current={active(href) ? "page" : undefined}
          className={`flex min-h-[38px] items-center gap-2.5 rounded-lg px-2.5 py-2 text-[12.5px] whitespace-nowrap md:whitespace-normal ${active(href) ? "bg-brand font-semibold text-ink" : "text-[#d9dbd3] hover:bg-[#3d4138]"}`}>
          <Icon size={16} aria-hidden className="shrink-0" />
          <span>{t(key)}</span>
          <Count n={menu[module]} className="md:ml-auto" />
        </Link>
      ))}
    </nav>
  );
}

export function StaffShell({ children }: { children: ReactNode }) {
  const { me, loading, signOut } = useSession();
  const { t } = useI18n();
  const pathname = usePathname();
  const marked = useMenuItem();
  const page = usePageTitle();
  const router = useRouter();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!loading && !me) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    if (me?.mfa_pending) router.replace("/login?mfa=1");
  }, [loading, me, pathname, router]);

  useEffect(() => {
    if (!me) return;
    const load = () => api.get<{ unread: number }>("/notifications?unread=true&limit=1")
      .then((r) => setUnread((r as { unread?: number }).unread ?? 0)).catch(() => undefined);
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, [me, pathname]);

  if (loading || !me) return <div className="p-6"><Loading /></div>;
  const nav = NAV.filter((n) => me.modules.includes(n.module));
  const active = (href: string) => (marked ? href === marked : href === "/" ? pathname === "/" : pathname.startsWith(href));
  const here = nav.find((n) => active(n.href));
  const title = page?.title ?? (here ? t(here.key) : "");
  const initials = me.display_name.split(/\s+/).map((x) => x[0]).slice(0, 2).join("").toUpperCase();

  return (
    <PendingProvider active={!me.mfa_pending}>
    <div className="grid min-h-dvh grid-cols-1 content-start md:content-stretch md:grid-cols-[212px_minmax(0,1fr)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-2">{t("common.skip_to_content")}</a>
      <aside className="no-print flex min-w-0 flex-col gap-4 bg-sidebar p-3 text-[#f5f5f1] md:sticky md:top-0 md:h-dvh md:gap-5 md:px-3 md:py-5">
        <Brand />
        <Nav items={nav} active={active} />
        <p className="mt-auto hidden px-2 text-[10px] leading-relaxed text-[#adb2a5] md:block">
          {t("brand.technology_by")}<br />{CREDIT}
        </p>
      </aside>
      <div className="min-w-0">
        <header className="no-print flex flex-wrap items-center gap-2.5 border-b border-line bg-white px-3.5 py-3 md:px-6 md:py-3.5">
          <div className="min-w-0 flex-1 basis-40">
            <div className="truncate text-xs text-muted">{page?.crumb ?? me.roles.map((r) => t(`role.${r}`)).join(", ")}</div>
            <h1 className="text-[19px] leading-tight font-bold tracking-[-0.02em] break-words">{title}</h1>
          </div>
          <div className="flex items-center gap-2">
            <LanguageSelect className="[&>span]:sr-only" />
            <Link href="/notifications" className="btn-secondary relative px-2.5" aria-label={t("nav.notifications")}>
              <Bell size={16} aria-hidden />
              {unread ? <span data-testid="unread" className="absolute -top-1 -right-1 rounded-full bg-bad px-1.5 text-[10px] leading-4 font-bold text-white">{unread > 99 ? "99+" : unread}</span> : null}
            </Link>
            <Link href="/account" className="btn-secondary py-0.5 pr-2.5 pl-1.5 font-normal" aria-label={`${t("nav.account")}: ${me.display_name}`}>
              <span aria-hidden className="grid h-7 w-7 place-items-center rounded-full bg-brand text-[11px] font-bold">{initials}</span>
              <span className="hidden max-w-40 truncate text-[12.5px] sm:inline">{me.display_name}</span>
            </Link>
            <button type="button" className="btn-secondary px-2.5" onClick={signOut} aria-label={t("auth.sign_out")}>
              <LogOut size={16} aria-hidden />
            </button>
          </div>
        </header>
        <OfflineBar />
        <main id="main" className="grid grid-cols-[minmax(0,1fr)] content-start gap-[18px] px-3 pt-3.5 pb-12 md:px-6 md:pt-[22px] md:pb-16">{children}</main>
      </div>
    </div>
    </PendingProvider>
  );
}
