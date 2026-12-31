import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import { te } from "@/lib/i18n/te";
import { loadLocale, tOr, translate, type TFunc } from "@/lib/i18n";

const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe("dictionaries", () => {
  it("Telugu and Hindi cover every English key with the same placeholders", () => {
    for (const [name, dict] of [["te", te], ["hi", hi]] as const) {
      expect(Object.keys(dict).sort(), name).toEqual(Object.keys(en).sort());
      for (const k of Object.keys(en) as (keyof typeof en)[]) {
        expect(dict[k].trim().length, `${name}.${k}`).toBeGreaterThan(0);
        expect(vars(dict[k]), `${name}.${k}`).toEqual(vars(en[k]));
      }
    }
  });
  it("offers exactly three client quotation actions and no reject action", () => {
    const actions = Object.keys(en).filter((k) => k.startsWith("portal.action_"));
    expect(actions.sort()).toEqual(["portal.action_APPROVE", "portal.action_REQUEST_CORRECTION", "portal.action_REQUEST_NEW_QUOTATION"]);
    expect(Object.keys(en).some((k) => /quote_action\.REJECT|portal\.action_REJECT/i.test(k))).toBe(false);
  });
});

describe("translate", () => {
  it("fills placeholders and falls back to English", async () => {
    expect(translate("en", "dashboard.title", { name: "Team" })).toBe("Welcome, Team");
    expect(translate("hi", "common.save")).toBe(en["common.save"]); // until it has been fetched
    await loadLocale("hi");
    expect(translate("hi", "common.save")).toBe(hi["common.save"]);
  });
  it("turns unknown enum keys into readable text", () => {
    expect(translate("te", "status.some_new_state")).toBe("some new state");
  });
  it("tOr uses the fallback when no translation exists", () => {
    const t: TFunc = (k, v) => translate("en", k, v);
    expect(tOr(t, "handover_item.custom_check", "Custom check")).toBe("Custom check");
    expect(tOr(t, "handover_item.walkthrough", "x")).toBe("Client walkthrough");
  });
});
