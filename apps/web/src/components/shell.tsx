"use client";

import {
  Bell, BookOpen, Bug, Building2, CalendarCheck, ChevronDown, ClipboardCheck, FileBarChart, FileText, Footprints, LayoutDashboard, ListChecks, LogOut, MapPin,
  Menu as MenuIcon, Package, Receipt, ReceiptIndianRupee, Settings, ShieldCheck, Users, Wallet, X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { usePageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { Button, ConfirmButton, Count, Line, Loading, Modal } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { LOCALES, errorText, useI18n, type Locale } from "@/lib/i18n";
import { flushDrafts, listDrafts, removeDraft, type Draft } from "@/lib/offline";
import { PendingProvider, usePending } from "@/lib/pending";
import { useMenuItem } from "@/lib/menu";
import { useSession } from "@/lib/session";
import { useModalDialog } from "@/lib/top-dialog";

type NavItem = { href: string; key: string; module: string; icon: typeof LayoutDashboard };

const NAV: NavItem[] = [
  { href: "/", key: "nav.dashboard", module: "dashboard", icon: LayoutDashboard },
  { href: "/enquiries", key: "nav.enquiries", module: "enquiries", icon: Users },
  { href: "/visits", key: "nav.visits", module: "site_visits", icon: Footprints },
  { href: "/quotations", key: "nav.quotations", module: "quotations", icon: FileText },
  { href: "/invoices", key: "nav.invoices", module: "invoices", icon: ReceiptIndianRupee },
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
    <div className={`leading-none font-extrabold whitespace-nowrap tracking-[-0.065em] ${compact ? "text-xl" : "px-2 pt-2 pb-3 text-[23px]"}`}>
      HYD<span className="text-brand">.</span> STUDIO
      {!compact ? <small className="mt-2 block text-[9.5px] font-medium tracking-[0.08em] text-[#c0c3b8]">HOUSE OF YOUR DREAMS</small> : null}
    </div>
  );
}

/** Work that was done without a connection: how much waits, what it is, and why something was not accepted. */
function OfflineBar() {
  const { t, locale } = useI18n();
  const toast = useToast();
  const [online, setOnline] = useState(true);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(() => listDrafts().then(setDrafts).catch(() => undefined), []);
  const send = useCallback(async () => {
    setBusy(true);
    const r = await flushDrafts().catch(() => ({ sent: 0, failed: 0, problem: undefined }));
    if (r.sent) toast.success(t("offline.synced", { n: r.sent }));
    if (r.failed) toast.warning(t("offline.sync_failed", { n: r.failed }), r.problem ? errorText(t, r.problem) : undefined);
    await refresh();
    setBusy(false);
  }, [refresh, t, toast]);
  useEffect(() => {
    const goOnline = () => { setOnline(true); void send(); };
    const goOffline = () => setOnline(false);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- syncs with the browser's online status on mount
    setOnline(navigator.onLine);
    void refresh();
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    const id = setInterval(refresh, 15000);
    return () => { window.removeEventListener("online", goOnline); window.removeEventListener("offline", goOffline); clearInterval(id); };
  }, [refresh, send]);
  const shown = open && drafts.length > 0;
  if (online && !drafts.length) return null;
  return (
    <>
      <div className="notice flex flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-none border-b border-[#f0dca0] text-center" role="status">
        <span>{!online ? t("offline.banner") : null} {drafts.length ? t("offline.pending", { n: drafts.length }) : null}</span>
        {drafts.length ? <button type="button" className="font-semibold underline" onClick={() => setOpen(true)}>{t("offline.view")}</button> : null}
      </div>
      <Modal open={shown} onClose={() => setOpen(false)} title={t("offline.title")}>
        {drafts.map((d) => (
          <Line key={d.id} title={d.label} hint={<>{fmtDateTime(d.createdAt, locale)}<span className={`block ${d.problem ? "text-bad" : ""}`}>{d.problem ? errorText(t, d.problem) : t("offline.waiting")}</span></>}
            right={<ConfirmButton variant="ghost" className="min-h-8 px-2.5 text-xs" label={t("common.remove")} text={t("offline.remove_confirm")}
              onConfirm={async () => { await removeDraft(d.id); await refresh(); }} />} />
        ))}
        <Button className="mt-4" busy={busy} disabled={!online} onClick={() => void send()}>{t("offline.send_now")}</Button>
      </Modal>
    </>
  );
}

/** The menu fits most screens without scrolling. Where it does not, its ends fade instead of showing a scroll bar. */
function Nav({ items, active, onPick, roomy }: { items: NavItem[]; active: (href: string) => boolean; onPick?: () => void; roomy?: boolean }) {
  const { t } = useI18n();
  const { menu } = usePending();
  const ref = useRef<HTMLElement>(null);
  const current = items.find((i) => active(i.href))?.href;
  useEffect(() => {
    const nav = ref.current;
    if (!nav) return;
    const mark = () => {
      nav.toggleAttribute("data-more-above", nav.scrollTop > 2);
      nav.toggleAttribute("data-more-below", nav.scrollTop + nav.clientHeight < nav.scrollHeight - 2);
    };
    const item = nav.querySelector<HTMLElement>("[aria-current=page]");
    if (item) {
      const [box, it] = [nav.getBoundingClientRect(), item.getBoundingClientRect()];
      if (it.top < box.top || it.bottom > box.bottom) nav.scrollTop += it.top - box.top - (nav.clientHeight - it.height) / 2;
    }
    mark();
    nav.addEventListener("scroll", mark, { passive: true });
    const size = new ResizeObserver(mark);
    size.observe(nav);
    return () => { nav.removeEventListener("scroll", mark); size.disconnect(); };
  }, [current, items.length]);
  return (
    <div className="relative flex min-h-0 flex-col">
    <nav ref={ref} aria-label={t("nav.main")} className="menu-scroll grid min-h-0 content-start gap-[3px] overflow-y-auto overscroll-contain">
      {items.map(({ href, key, module, icon: Icon }) => (
        <Link key={href} href={href} onClick={onPick} aria-current={active(href) ? "page" : undefined}
          className={`menu-item flex items-center rounded-lg ${roomy ? "min-h-11 gap-3 px-3 py-2 text-[14.5px]" : "min-h-[37px] gap-2.5 px-2.5 py-1.5 text-[12.5px]"} ${active(href) ? "bg-brand font-semibold text-ink" : "text-[#d9dbd3] hover:bg-[#3d4138]"}`}>
          <Icon size={roomy ? 18 : 16} aria-hidden className="shrink-0" />
          <span className="min-w-0 break-words">{t(key)}</span>
          <Count n={menu[module]} className="ml-auto" />
        </Link>
      ))}
    </nav>
    <ChevronDown size={18} aria-hidden className="menu-more pointer-events-none absolute -bottom-3 left-1/2 hidden -translate-x-1/2 text-brand" />
    </div>
  );
}

const initialsOf = (name: string) => name.split(/\s+/).map((x) => x[0]).slice(0, 2).join("").toUpperCase();
const DESKTOP = "(min-width: 64rem)";

/** On phones and tablets: a button that opens the whole menu from the side, with the person's own things underneath. */
function MobileMenu({ items, active, onSignOut }: { items: NavItem[]; active: (href: string) => boolean; onSignOut: () => void }) {
  const { t } = useI18n();
  const { me } = useSession();
  const { menu } = usePending();
  const pathname = usePathname();
  // Remembers the page it was opened on, so the browser's back button closes it too.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === pathname;
  const close = useCallback(() => setOpenOn(null), []);
  const ref = useRef<HTMLDialogElement>(null);
  useModalDialog(ref, open);
  useEffect(() => {
    if (!open) return;
    const wide = window.matchMedia(DESKTOP);
    const onWide = () => { if (wide.matches) close(); };
    wide.addEventListener("change", onWide);
    return () => wide.removeEventListener("change", onWide);
  }, [open, close]);
  const waiting = items.reduce((sum, i) => sum + (menu[i.module] ?? 0), 0);
  const row = "flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-[14.5px] text-[#d9dbd3] hover:bg-[#3d4138]";
  return (
    <>
      <button type="button" className="btn-secondary relative h-11 w-11 shrink-0 px-0 lg:hidden" aria-label={t("nav.open_menu")} aria-haspopup="dialog" aria-expanded={open}
        onClick={() => setOpenOn(pathname)}>
        <MenuIcon size={20} aria-hidden />
        <span className="absolute -top-1.5 -right-1.5"><Count n={waiting} /></span>
      </button>
      {/* A press beside the menu closes it; Escape does the same. */}
      <dialog ref={ref} data-drawer aria-label={t("nav.menu")} onClose={close} onClick={(e) => { if (e.target === e.currentTarget) close(); }}
        className="no-print drawer m-0 h-dvh max-h-none w-[min(310px,86vw)] max-w-none bg-sidebar p-0 text-left text-[#f5f5f1] shadow-2xl backdrop:bg-black/50">
        {open && me ? (
          <div className="flex h-full flex-col gap-3 px-3 pt-3 pb-[max(12px,env(safe-area-inset-bottom))]">
            <div className="flex items-start justify-between gap-2">
              <Brand />
              <button type="button" className="grid h-11 w-11 shrink-0 place-items-center rounded-lg hover:bg-[#3d4138]" aria-label={t("nav.close_menu")} onClick={close}>
                <X size={20} aria-hidden />
              </button>
            </div>
            <Nav items={items} active={active} onPick={close} roomy />
            <div className="mt-auto grid gap-[3px] border-t border-[#40443b] pt-3">
              <Link href="/account" onClick={close} className={row}>
                <span aria-hidden className="-ml-1 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-brand text-[11px] font-bold text-ink">{initialsOf(me.display_name)}</span>
                <span className="min-w-0"><b className="block truncate text-[13.5px] font-semibold text-white">{me.display_name}</b><span className="block truncate text-[11.5px]">{t("nav.account")}</span></span>
              </Link>
              <div className="flex items-center gap-2">
                <button type="button" className={`${row} flex-1`} onClick={onSignOut}><LogOut size={18} aria-hidden className="shrink-0" />{t("auth.sign_out")}</button>
                <LanguageSelect className="shrink-0 [&>select]:min-h-10 [&>span]:sr-only" />
              </div>
            </div>
          </div>
        ) : null}
      </dialog>
    </>
  );
}

export function StaffShell({ children }: { children: ReactNode }) {
  const { me, loading, ended, signOut } = useSession();
  const { t } = useI18n();
  const toast = useToast();
  const pathname = usePathname();
  const marked = useMenuItem();
  const page = usePageTitle();
  const router = useRouter();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!loading && !me) router.replace(`/login?${ended ? "ended=1&" : ""}next=${encodeURIComponent(pathname)}`);
    if (me?.mfa_pending) router.replace("/login?mfa=1");
  }, [loading, me, ended, pathname, router]);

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
  /** Signing out clears this device, so work that could not be sent yet would be lost. */
  const leave = async () => {
    const unsent = navigator.onLine ? 0 : (await listDrafts().catch(() => [])).length;
    if (unsent) toast.warning(t("auth.unsent_title"), t("auth.unsent_warning", { n: unsent }));
    else await signOut();
  };

  return (
    <PendingProvider active={!me.mfa_pending}>
    <div className="grid min-h-dvh grid-cols-1 content-start lg:grid-cols-[212px_minmax(0,1fr)] lg:content-stretch">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-2">{t("common.skip_to_content")}</a>
      <aside className="no-print sidebar hidden min-w-0 flex-col gap-4 bg-sidebar px-3 py-5 text-[#f5f5f1] lg:sticky lg:top-0 lg:flex lg:h-dvh">
        <Brand />
        <Nav items={nav} active={active} />
        <p className="sidebar-credit mt-auto px-2 text-[10px] leading-relaxed text-[#adb2a5]">
          {t("brand.technology_by")}<br />{CREDIT}
        </p>
      </aside>
      <div className="min-w-0">
        <header className="no-print sticky top-0 z-20 flex items-center gap-2.5 border-b border-line bg-white px-3 py-2.5 lg:static lg:px-6 lg:py-3.5">
          <MobileMenu items={nav} active={active} onSignOut={() => void leave()} />
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs text-muted">{page?.crumb ?? me.roles.map((r) => t(`role.${r}`)).join(", ")}</div>
            <h1 className="line-clamp-2 text-[17px] leading-tight font-bold tracking-[-0.02em] break-words lg:line-clamp-none lg:text-[19px]">{title}</h1>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <LanguageSelect className="hidden lg:flex [&>span]:sr-only" />
            <Link href="/notifications" className="btn-secondary relative h-11 w-11 px-0 lg:h-auto lg:w-auto lg:px-2.5" aria-label={t("nav.notifications")}>
              <Bell size={16} aria-hidden className="max-lg:h-[18px] max-lg:w-[18px]" />
              {unread ? <span data-testid="unread" className="absolute -top-1 -right-1 rounded-full bg-bad px-1.5 text-[10px] leading-4 font-bold text-white">{unread > 99 ? "99+" : unread}</span> : null}
            </Link>
            <Link href="/account" className="btn-secondary hidden py-0.5 pr-2.5 pl-1.5 font-normal lg:inline-flex" aria-label={`${t("nav.account")}: ${me.display_name}`}>
              <span aria-hidden className="grid h-7 w-7 place-items-center rounded-full bg-brand text-[11px] font-bold">{initialsOf(me.display_name)}</span>
              <span className="max-w-40 truncate text-[12.5px]">{me.display_name}</span>
            </Link>
            <button type="button" className="btn-secondary hidden px-2.5 lg:inline-flex" onClick={() => void leave()} aria-label={t("auth.sign_out")}>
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
