// UI load test: real browsers use the app while the API load test runs. Prints how long each screen takes until it is complete.
//   BASE=http://localhost:3000 HYD_DEV_PASSWORD=... LOAD_ACCOUNTS=accounts.json BROWSERS=4 SECONDS_=60 node tests/load/ui_load.mjs
// Needs Playwright (cd apps/web && npm ci) or a global one. Never point this at the live site.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.BASE ?? "http://localhost:3000";
const accounts = JSON.parse(readFileSync(process.env.LOAD_ACCOUNTS, "utf8")).staff;
const MENU = { owner: ["/enquiries", "/visits", "/projects", "/approvals", "/"], manager: ["/projects", "/visits", "/"], supervisor: ["/visits", "/my/tasks", "/projects", "/"], worker: ["/my/tasks", "/attendance", "/"] };
const until = Date.now() + Number(process.env.SECONDS_ ?? 60) * 1000;
const times = {};
const problems = [];
const note = (name, ms) => (times[name] ??= []).push(ms);

/** Complete: the menu item is current, a heading is there, and nothing says that it is still loading. */
const complete = (page, path) => page.waitForFunction((p) => location.pathname === p && document.querySelector("main h1")
  && ![...document.querySelectorAll("main [role=status]")].some((e) => /loading/i.test(e.textContent)), path, { timeout: 30_000, polling: "raf" });

const browser = await chromium.launch();
async function person(role, email) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  page.on("pageerror", (e) => problems.push(`${role}: ${e.message}`));
  page.on("response", (r) => { if (r.status() >= 400 && r.url().includes("/api/") && !r.url().endsWith("/me")) problems.push(`${role}: ${r.status()} ${new URL(r.url()).pathname}`); });
  await page.goto(`${BASE}/login`);
  await page.fill("input[type=email]", email);
  await page.fill("input[type=password]", process.env.HYD_DEV_PASSWORD);
  let t = Date.now();
  await page.click("button[type=submit]");
  await complete(page, "/");
  note("sign in, until the dashboard is complete", Date.now() - t);
  for (let i = 0; Date.now() < until; i += 1) {
    const path = MENU[role][i % MENU[role].length];
    t = Date.now();
    await page.locator(`nav a[href="${path}"]`).first().click();
    await complete(page, path);
    note(path, Date.now() - t);
    await page.waitForTimeout(1500 + Math.random() * 1500);
    if (path === "/projects" && await page.locator("main [data-title] a[href^='/projects/']:not([href*='?'])").count()) {
      t = Date.now();
      await page.locator("main [data-title] a[href^='/projects/']:not([href*='?'])").first().click();
      await page.waitForFunction(() => document.querySelector("main [role=tablist]") && ![...document.querySelectorAll("main [role=status]")].some((e) => /loading/i.test(e.textContent)), null, { timeout: 30_000 });
      note("/projects/:id", Date.now() - t);
      await page.waitForTimeout(1500);
    }
  }
  await context.close();
}
const roles = Object.keys(MENU);
await Promise.all(Array.from({ length: Number(process.env.BROWSERS ?? 4) }, (_, i) => {
  const role = roles[i % roles.length];
  return person(role, accounts[role][Math.floor(i / roles.length) % accounts[role].length]).catch((e) => problems.push(`${role}: ${e.message.split("\n")[0]}`));
}));
await browser.close();
const at = (xs, p) => xs.sort((a, b) => a - b)[Math.min(xs.length - 1, Math.floor(xs.length * p))];
console.log("screen".padEnd(44), "times   half under   95% under   slowest");
for (const [name, xs] of Object.entries(times)) console.log(name.padEnd(44), String(xs.length).padStart(5), `${at(xs, 0.5)} ms`.padStart(12), `${at(xs, 0.95)} ms`.padStart(11), `${Math.max(...xs)} ms`.padStart(9));
console.log(problems.length ? `problems (${problems.length}):\n${[...new Set(problems)].join("\n")}` : "no errors");
