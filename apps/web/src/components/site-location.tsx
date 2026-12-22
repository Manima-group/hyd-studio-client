"use client";

import { MapPin } from "lucide-react";
import { useState, type FormEvent } from "react";

import { Button, TextField, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { readLocation } from "@/lib/geo";
import { useI18n } from "@/lib/i18n";

export type Site = {
  site_address: string | null; site_latitude: number | null; site_longitude: number | null; site_map_url: string | null; directions_url: string | null;
};

/** Opens the phone's maps app with the route to the site. */
export function Directions({ href, label, small }: { href: string | null | undefined; label?: string; small?: boolean }) {
  const { t } = useI18n();
  if (!href) return null;
  return (
    <a className={`btn-secondary ${small ? "min-h-8 px-2.5 text-xs" : ""}`} href={href} target="_blank" rel="noreferrer"
      aria-label={label ? `${t("visits.directions")}: ${label}` : undefined}>
      <MapPin size={14} aria-hidden />{t("visits.directions")}
    </a>
  );
}

/** One field for the exact place: a pasted map link or coordinates, or the place where the user is standing. */
export function LocationField({ value, onChange, error }: { value: string; onChange: (v: string) => void; error?: string }) {
  const { t } = useI18n();
  const [state, setState] = useState<"" | "busy" | "failed">("");
  const here = async () => {
    setState("busy");
    const r = await readLocation();
    if (r.latitude !== null && r.longitude !== null) onChange(`${r.latitude.toFixed(6)}, ${r.longitude.toFixed(6)}`);
    setState(r.latitude === null ? "failed" : "");
  };
  return (
    <div className="grid gap-1.5">
      <TextField label={t("site.map_link")} value={value} onChange={(e) => onChange(e.target.value)} hint={t("site.map_link_hint")} error={error} />
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="secondary" className="min-h-8 px-2.5 text-xs" busy={state === "busy"} onClick={here}>{t("site.use_current")}</Button>
        {state === "failed" ? <span role="alert" className="muted">{t("site.location_failed")}</span> : null}
      </div>
    </div>
  );
}

/** Shows the site with directions to it, and lets those who manage the lead or project change it. `path` is the resource that owns the site. */
export function SiteLocation({ site, path, canEdit, onSaved }: { site: Site; path: string; canEdit: boolean; onSaved: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const exact = site.site_latitude !== null ? `${site.site_latitude}, ${site.site_longitude}` : site.site_map_url ?? "";
  const [form, setForm] = useState<{ address: string; location: string } | null>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form) return;
    if (await run(() => api.put(`${path}/site-location`, { address: form.address.trim() || null, location: form.location.trim() || null }), t("site.saved"))) {
      setForm(null);
      onSaved();
    }
  };
  if (form) {
    return (
      <form onSubmit={save} className="grid gap-2">
        <TextField label={t("projects.site_address")} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />
        <LocationField value={form.location} onChange={(location) => setForm({ ...form, location })} error={fieldErrors.location} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
          <Button type="button" variant="ghost" onClick={() => setForm(null)}>{t("common.cancel")}</Button>
        </div>
      </form>
    );
  }
  return (
    <div className="grid gap-2">
      <p className="text-[13px]">{site.site_address ?? (exact ? null : t("site.none"))}</p>
      {exact ? <p className="muted">✓ {t("site.exact")}</p> : site.site_address ? <p className="muted">{t("site.address_only")}</p> : null}
      <div className="flex flex-wrap gap-2">
        <Directions href={site.directions_url} />
        {canEdit ? <Button variant="secondary" onClick={() => setForm({ address: site.site_address ?? "", location: exact })}>
          {exact ? t("site.change") : t("site.set")}</Button> : null}
      </div>
    </div>
  );
}
