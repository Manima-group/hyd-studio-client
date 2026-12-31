import { act, render, screen } from "@testing-library/react";
import { useEffect } from "react";

import { ToastProvider, useToast } from "@/components/toast";
import { ApiError } from "@/lib/api";
import { I18nProvider, translate, type TFunc } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { describeError, doneText, fieldText } from "@/lib/messages";

const t: TFunc = (k, v) => translate("en", k, v);
const fail = (status: number, code: string, fields: Record<string, string> = {}, correlation_id?: string) =>
  new ApiError(status, { error: { code, message: "English for developers", message_key: `errors.${code}`, fields, correlation_id } }, "");

describe("describeError", () => {
  it("names the fields that are missing or wrong", () => {
    const p = describeError(t, fail(422, "validation_error", { due_date: "required", new_password: "too_short:12", some_new_field: "never_seen" }));
    expect(p.kind).toBe("warning");
    expect(p.details).toEqual(["Due date: this is needed", "New password: use at least 12 characters", "Some new field: this is not valid"]);
  });
  it("lists what keeps a handover from finishing", () => {
    expect(describeError(t, fail(422, "handover_blocked", { blockers: "snags_open,walkthrough" })).details).toEqual([en["blocker.snags_open"], en["blocker.walkthrough"]]);
  });
  it("keeps the reference number for faults of ours, and only for those", () => {
    expect(describeError(t, fail(500, "internal_error", {}, "abcdef1234567890")).text).toContain("Reference: abcdef12");
    expect(describeError(t, fail(422, "quote_empty", {}, "abcdef1234567890")).text).toBe(en["errors.quote_empty"]);
  });
  it("explains answers that did not come from the API", () => {
    expect(describeError(t, new ApiError(502, null, "Bad Gateway")).text).toBe(en["errors.service_unavailable"]);
    expect(describeError(t, new ApiError(413, null, "")).text).toBe(en["errors.upload_too_large"]);
    expect(describeError(t, new ApiError(0, null, "")).title).toBe(en["toast.title_network"]);
  });
  it("never shows text meant for developers", () => {
    expect(describeError(t, fail(422, "not_translated_yet")).text).toBe(en["errors.http_error"]);
    expect(describeError(t, new TypeError("x is undefined")).text).toBe(en["errors.internal_error"]);
  });
});

it("says what an action did", () => {
  expect(doneText(t, "/bills/1/submit")).toBe("Sent for review.");
  expect(doneText(t, "/material-requests/1/decision", { decision: "reject" })).toBe(en["done.reject"]);
  expect(doneText(t, "/payments/1/decide-reversal", { approve: false })).toBe(en["done.keep"]);
  expect(doneText(t, "/something/else")).toBe("Saved");
  expect(fieldText(t, "more_than:0")).toBe("must be more than 0");
});

it("shows the same problem once, longer than good news", () => {
  vi.useFakeTimers();
  const ref: { current: ReturnType<typeof useToast> | null } = { current: null };
  function Grab() { const api = useToast(); useEffect(() => { ref.current = api; }, [api]); return null; }
  render(<I18nProvider><ToastProvider><Grab /></ToastProvider></I18nProvider>);
  act(() => { ref.current!.error(fail(422, "upload_type")); ref.current!.error(fail(422, "upload_type")); });
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  act(() => { vi.advanceTimersByTime(8000); });
  expect(screen.getByRole("alert")).toHaveTextContent("Use a photo (JPG or PNG) or a PDF.");
  act(() => { vi.advanceTimersByTime(4000); });
  expect(screen.queryByRole("alert")).toBeNull();
  vi.useRealTimers();
});
