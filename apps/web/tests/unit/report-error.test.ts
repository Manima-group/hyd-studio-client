import { describe, expect, it } from "vitest";

import { isFromApp } from "@/lib/report-error";

const failure = (stack: string) => Object.assign(new Error("x"), { stack });

describe("errors worth reporting", () => {
  it("keeps the app's own", () => {
    expect(isFromApp(failure("TypeError: x\n    at a (https://app.example.com/_next/static/chunks/a.js:1:20)"))).toBe(true);
  });
  it("leaves out those of browser extensions", () => {
    expect(isFromApp("Could not refresh the token")).toBe(false); // a bare text, as one extension rejects with
    expect(isFromApp(undefined)).toBe(false);
    expect(isFromApp(failure("Error: x\n    at chrome-extension://abc/content.js:1:2"))).toBe(false);
    expect(isFromApp(failure("Error: x\n    at moz-extension://abc/a.js:1:2\n    at https://app.example.com/_next/static/chunks/a.js:1:2"))).toBe(false);
  });
});
