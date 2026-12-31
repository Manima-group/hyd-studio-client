"use client";

import { Camera, Eye, Pencil } from "lucide-react";
import { useState, type FormEvent } from "react";

import { clean, useForm } from "@/components/project/common";
import { ROOM_TYPES } from "@/components/project/planning";
import { Button, ConfirmButton, Empty, Modal, SelectField, TextField, useAction, useUploaded } from "@/components/ui";
import type { Measurement, VisitDetail, VisitPhoto } from "@/components/visits";
import { api, uploadWithProgress } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { lighterPhoto } from "@/lib/photo";

const SMALL = "min-h-8 px-2.5 text-xs";
/** Feet in one of each unit. Feet themselves are entered with inches. */
const FEET_IN: Record<string, number> = { ft: 1, in: 1 / 12, yd: 3, m: 1 / 0.3048, cm: 0.01 / 0.3048 };
const UNITS = ["ft", "in", "yd", "m", "cm"];
const total = (ft: string | null, inches: string | null) => Number(ft ?? 0) + Number(inches ?? 0) / 12;
const round = (n: number) => String(Math.round(n * 100) / 100);
const inUnit = (ft: string | null, inches: string | null, unit: string) => round(total(ft, inches) / FEET_IN[unit]);

function useSizes() {
  const { t } = useI18n();
  const side = (ft: string | null, inches: string | null, unit: string) =>
    unit === "ft" ? `${Number(ft ?? 0)}'${Number(inches ?? 0) ? ` ${Number(inches)}"` : ""}` : `${inUnit(ft, inches, unit)} ${t(`measure_short.${unit}`)}`;
  return {
    /** The size as it was entered. */
    size: (m: Measurement) => [side(m.length_ft, m.length_in, m.unit), side(m.width_ft, m.width_in, m.unit),
      ...(m.height_ft !== null ? [side(m.height_ft, m.height_in, m.unit)] : [])].join(" × "),
    area: (sqft: number) => `${round(sqft)} ${t("unit.sq_ft")} · ${round(sqft / 9)} ${t("unit.sq_yd")} · ${round(sqft * 0.09290304)} ${t("unit.sq_m")}`,
  };
}

/** Uploads one or more photos, of one room or of the site in general. */
function usePhotoUpload(visitId: string, onDone: () => void) {
  const uploaded = useUploaded();
  const { run } = useAction();
  const [pct, setPct] = useState<number | null>(null);
  const upload = async (files: File[], roomId?: string) => {
    let done = 0;
    for (const file of files) {
      const form = new FormData();
      form.set("file", await lighterPhoto(file));
      if (roomId) form.set("measurement_id", roomId);
      if (file.lastModified) form.set("taken_at", new Date(file.lastModified).toISOString());
      setPct(0);
      if (await run(() => uploadWithProgress(`/site-visits/${visitId}/photos`, form, setPct))) done += 1;
    }
    uploaded(done, files.length);
    setPct(null);
    onDone();
  };
  return { upload, pct };
}

function PhotoPicker({ label, name, pct, onPick }: { label: string; name?: string; pct: number | null; onPick: (files: File[]) => void }) {
  const { t } = useI18n();
  return (
    <label className={`btn-secondary cursor-pointer ${SMALL} focus-within:outline-2`}>
      <Camera size={14} aria-hidden />{pct !== null ? t("media.uploading", { pct }) : label}
      <input type="file" accept="image/jpeg,image/png,image/webp,video/mp4,video/quicktime" multiple className="sr-only" disabled={pct !== null}
        aria-label={name ? `${label}: ${name}` : label} onChange={(e) => { onPick(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
    </label>
  );
}

function Picture({ photo: m, large }: { photo: VisitPhoto; large?: boolean }) {
  const { t } = useI18n();
  if (!m.mime.startsWith("image/")) return <span className="flex aspect-square items-center justify-center text-xs text-muted">{m.mime}</span>;
  const src = large ? (m.variants.includes("web") ? `${m.url}?variant=web` : m.url) : (m.thumb_url ?? m.url);
  return <img src={src} alt={m.caption ?? t("media.photo")} loading="lazy" className={large ? "max-h-[60vh] w-full object-contain" : "aspect-square w-full object-cover"} />;
}

const BLANK = { room_name: "", room_type: "living", unit: "ft", length_ft: "", length_in: "", width_ft: "", width_in: "", height_ft: "", height_in: "",
  length: "", width: "", height: "", notes: "" };

function asForm(m: Measurement) {
  const own = m.unit !== "ft";
  const n = (v: string | null) => (own || v === null || !Number(v) ? "" : String(Number(v)));
  const u = (ft: string | null, inches: string | null) => (own && ft !== null ? inUnit(ft, inches, m.unit) : "");
  return { room_name: m.room_name, room_type: m.room_type, unit: m.unit, length_ft: n(m.length_ft), length_in: n(m.length_in), width_ft: n(m.width_ft),
    width_in: n(m.width_in), height_ft: n(m.height_ft), height_in: n(m.height_in), length: u(m.length_ft, m.length_in), width: u(m.width_ft, m.width_in),
    height: u(m.height_ft, m.height_in), notes: m.notes ?? "" };
}

/** Adds a room together with its photos, or changes the measurements of one. */
function RoomForm({ visitId, room, onDone }: { visitId: string; room?: Measurement; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const { area } = useSizes();
  const first = room ? asForm(room) : BLANK;
  const [f, set, setF] = useForm(first);
  const [files, setFiles] = useState<File[]>([]);
  const { upload, pct } = usePhotoUpload(visitId, onDone);
  const feet = f.unit === "ft";
  const sqft = feet ? total(f.length_ft, f.length_in) * total(f.width_ft, f.width_in) : Number(f.length) * Number(f.width) * FEET_IN[f.unit] ** 2;
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const { length_ft, length_in, width_ft, width_in, height_ft, height_in, length, width, height, ...rest } = f;
    const sizes = feet ? { length_ft: length_ft || "0", length_in: length_in || "0", width_ft: width_ft || "0", width_in: width_in || "0", height_ft, height_in } : { length, width, height };
    const body = clean({ ...rest, ...sizes });
    const path = `/site-visits/${visitId}/measurements`;
    const r = await run(() => (room ? api.put<VisitDetail>(`${path}/${room.id}`, body) : api.post<VisitDetail & { measurement_id: string }>(path, body)), t("saved.room"));
    if (!r) return;
    if (!room) setF({ ...BLANK, unit: f.unit });
    setFiles([]);
    if (files.length && "measurement_id" in r) await upload(files, String(r.measurement_id));
    else onDone();
  };
  const size = (k: keyof typeof BLANK, label: string, required = false) => (
    <TextField label={label} type="number" inputMode="decimal" step="any" min="0" max={k.endsWith("_in") ? "11.99" : undefined} required={required}
      value={f[k]} onChange={set(k)} error={fieldErrors[k]} />
  );
  const inUnits = (k: string) => `${t(`measure.${k}`)} (${t(`measure_short.${f.unit}`)})`;
  return (
    <form onSubmit={save} className="grid gap-2" aria-label={room ? t("visits.edit_room") : t("visits.add_room")}>
      <div className="grid gap-2 sm:grid-cols-3">
        <TextField label={t("measure.room_name")} required value={f.room_name} onChange={set("room_name")} />
        <SelectField label={t("planning.room_type")} value={f.room_type} onChange={set("room_type")} options={ROOM_TYPES.map((r) => ({ value: r, label: t(`room_type.${r}`) }))} />
        <SelectField label={t("measure.basis")} value={f.unit} onChange={set("unit")} options={UNITS.map((u) => ({ value: u, label: t(`measure_unit.${u}`) }))} />
      </div>
      {feet ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
          {size("length_ft", t("measure.length_ft"), true)}{size("length_in", t("measure.length_in"))}
          {size("width_ft", t("measure.width_ft"), true)}{size("width_in", t("measure.width_in"))}
          {size("height_ft", t("visits.height_ft"))}{size("height_in", t("visits.height_in"))}
        </div>
      ) : (
        <div className="grid grid-cols-3 gap-2">{size("length", inUnits("length"), true)}{size("width", inUnits("width"), true)}{size("height", inUnits("height"))}</div>
      )}
      {sqft > 0 ? <p className="text-xs font-semibold" role="status">{t("visits.floor_area")}: {area(sqft)}</p> : null}
      <TextField label={t("common.notes")} value={f.notes} onChange={set("notes")} />
      <div className="flex flex-wrap items-center gap-2">
        {!room ? <PhotoPicker label={t("visits.choose_photos")} pct={pct} onPick={(x) => setFiles([...files, ...x])} /> : null}
        {files.length ? <span className="muted">{t("visits.photos_n", { n: files.length })} · {files.map((x) => x.name).join(", ")}</span> : null}
        <Button type="submit" className={room ? "" : SMALL} busy={busy || pct !== null}>{room ? t("common.save") : t("visits.add_room")}</Button>
      </div>
    </form>
  );
}

/** Changes the caption of a photo, or the room it belongs to. */
function PhotoForm({ visit, photo, onDone }: { visit: VisitDetail; photo: VisitPhoto; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({ caption: photo.caption ?? "", measurement_id: photo.visit_room_id ?? "" });
  const path = `/site-visits/${visit.id}/photos/${photo.id}`;
  return (
    <form className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_auto_auto]" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.put(path, clean(f)), t("saved.photo"))) onDone();
    }}>
      <TextField label={t("media.caption")} value={f.caption} onChange={set("caption")} />
      <SelectField label={t("measure.room_name")} value={f.measurement_id} onChange={set("measurement_id")} placeholder={t("visits.not_one_room")}
        options={visit.measurements.map((m) => ({ value: m.id, label: m.room_name }))} />
      <Button type="submit" busy={busy}>{t("common.save")}</Button>
      <ConfirmButton variant="ghost" busy={busy} label={t("common.remove")} text={t("common.confirm_remove")}
        onConfirm={async () => { if (await run(() => api.post(`${path}/delete`), t("saved.photo_removed"))) onDone(); }} />
    </form>
  );
}

function Gallery({ visit, photos, edit }: { visit: VisitDetail; photos: VisitPhoto[]; edit?: () => void }) {
  const { t } = useI18n();
  const [editing, setEditing] = useState<string | null>(null);
  if (!photos.length) return <Empty>{t("visits.no_room_photos")}</Empty>;
  return photos.map((m) => (
    <figure key={m.id} className="overflow-hidden rounded-lg border border-line bg-[#f6f6f1]">
      <a href={m.url} target="_blank" rel="noreferrer"><Picture photo={m} large /></a>
      <figcaption className="grid gap-2 bg-white p-2 text-xs">
        {editing === m.id && edit ? <PhotoForm visit={visit} photo={m} onDone={() => { setEditing(null); edit(); }} /> : (
          <span className="flex items-center justify-between gap-2"><span>{m.caption ?? t("media.photo")}</span>
            {edit ? <Button variant="secondary" className={SMALL} onClick={() => setEditing(m.id)}><Pencil size={13} aria-hidden />{t("visits.edit_photo")}</Button> : null}</span>
        )}
      </figcaption>
    </figure>
  ));
}

function RoomCard({ visit, room, photos, edit }: { visit: VisitDetail; room: Measurement | null; photos: VisitPhoto[]; edit?: () => void }) {
  const { t } = useI18n();
  const { size, area } = useSizes();
  const { run, busy } = useAction();
  const [dialog, setDialog] = useState<"view" | "edit" | null>(null);
  const { upload, pct } = usePhotoUpload(visit.id, edit ?? (() => undefined));
  const name = room?.room_name ?? t("visits.other_photos");
  const facts = room ? <>
    <p className="text-[13px]">{size(room)}</p>
    <p className="muted">{area(Number(room.area_sqft))}</p>
    {room.notes ? <p className="muted">{room.notes}</p> : null}
  </> : <p className="muted">{t("visits.other_photos_hint")}</p>;
  return (
    <section aria-label={name} className="grid gap-2 rounded-lg border border-line p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 basis-48">
          <h3 className="text-[13px] font-semibold break-words">{name}{" "}
            {photos.length ? <span className="tag-info">{t("visits.photos_n", { n: photos.length })}</span> : room ? <span className="tag-warn">{t("visits.no_room_photos")}</span> : null}</h3>
          {facts}
        </div>
        <div className="flex flex-wrap gap-2">
          {room || photos.length ? <Button variant="secondary" className={SMALL} aria-label={`${t("review.view")}: ${name}`} onClick={() => setDialog("view")}><Eye size={14} aria-hidden />{t("review.view")}</Button> : null}
          {edit && room ? <Button variant="secondary" className={SMALL} aria-label={`${t("common.edit")}: ${name}`} onClick={() => setDialog("edit")}><Pencil size={13} aria-hidden />{t("common.edit")}</Button> : null}
          {edit ? <PhotoPicker label={t("visits.add_photos")} name={name} pct={pct} onPick={(x) => void upload(x, room?.id)} /> : null}
        </div>
      </div>
      {photos.length ? (
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
          {photos.map((m) => (
            <button key={m.id} type="button" className="overflow-hidden rounded-md border border-line bg-white" onClick={() => setDialog("view")}><Picture photo={m} /></button>
          ))}
        </div>
      ) : null}
      <Modal open={dialog === "view"} onClose={() => setDialog(null)} title={name} wide>
        <div className="grid gap-3"><div>{facts}</div><Gallery visit={visit} photos={photos} edit={edit} /></div>
      </Modal>
      {edit && room ? (
        <Modal open={dialog === "edit"} onClose={() => setDialog(null)} title={`${t("visits.edit_room")}: ${name}`} wide>
          <RoomForm visitId={visit.id} room={room} onDone={() => { setDialog(null); edit(); }} />
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
            <ConfirmButton variant="ghost" busy={busy} label={t("visits.remove_room")} text={`${t("common.confirm_remove")} ${t("visits.remove_room_hint")}`}
              onConfirm={async () => { if (await run(() => api.post(`/site-visits/${visit.id}/measurements/${room.id}/delete`), t("saved.room_removed"))) { setDialog(null); edit(); } }} />
            <span className="muted">{t("visits.remove_room_hint")}</span>
          </div>
        </Modal>
      ) : null}
    </section>
  );
}

/** Every measured room with its own photos. With `edit`, called after each change, rooms and photos can be added and changed. */
export function VisitRooms({ visit, edit }: { visit: VisitDetail; edit?: () => void }) {
  const { t } = useI18n();
  const loose = visit.photos.filter((m) => !m.visit_room_id);
  return (
    <div className="grid gap-3">
      {visit.measurements.length ? visit.measurements.map((r) => (
        <RoomCard key={r.id} visit={visit} room={r} photos={visit.photos.filter((m) => m.visit_room_id === r.id)} edit={edit} />
      )) : edit ? <Empty>{t("visits.no_rooms")}</Empty> : null}
      {edit ? (
        <div className="rounded-lg bg-[#f6f6f1] p-3">
          <h3 className="mb-2 text-[13px] font-semibold">{t("visits.add_room")}</h3>
          <RoomForm visitId={visit.id} onDone={edit} />
        </div>
      ) : null}
      {loose.length || edit ? <RoomCard visit={visit} room={null} photos={loose} edit={edit} /> : null}
    </div>
  );
}
