import { createHmac } from "node:crypto";

import { expect, test, type Page } from "@playwright/test";

import { E2E_PASSWORD } from "./global-setup";
import { ROLE_EMAIL, signIn } from "./helpers";

/** The six digits an authenticator app shows for a setup key. */
function code(key: string): string {
  const bits = Array.from(key, (c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const secret = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const time = Buffer.alloc(8);
  time.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const mac = createHmac("sha1", secret).update(time).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const toast = (page: Page, text: string) => expect(page.locator("[data-toast]").filter({ hasText: text })).toBeVisible();

async function turnOn(page: Page): Promise<string> {
  await page.goto("/account");
  await page.getByRole("button", { name: "Set up two-step sign-in" }).click();
  const key = await page.locator("code").innerText();
  await page.getByLabel("Authentication code").fill(code(key));
  await page.getByRole("button", { name: "Enter the 6-digit code to turn it on" }).click();
  await toast(page, "Two-step sign-in is on.");
  return key;
}

test("a person turns two-step sign-in off, and an owner resets it for a lost phone", async ({ page, browser }) => {
  await signIn(page, "worker");
  const key = await turnOn(page);
  await page.getByRole("button", { name: "Turn off two-step sign-in" }).click();
  const box = page.getByRole("dialog");
  await box.getByLabel("Current password").fill("Not-The-Password-1");
  await box.getByLabel("Authentication code").fill(code(key));
  await box.getByRole("button", { name: "Turn off two-step sign-in" }).click();
  await toast(page, "Your current password is not correct");
  await expect(box).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/off-${test.info().project.name}.png` });
  await box.getByLabel("Current password").fill(E2E_PASSWORD);
  await box.getByLabel("Authentication code").fill(code(key));
  await box.getByRole("button", { name: "Turn off two-step sign-in" }).click();
  await toast(page, "Two-step sign-in is off.");
  await expect(page.getByRole("button", { name: "Set up two-step sign-in" })).toBeVisible();

  await turnOn(page);
  const office = await (await browser.newContext(test.info().project.use)).newPage();
  await signIn(office);
  await office.goto("/people");
  await office.getByLabel("Search").fill(ROLE_EMAIL("worker"));
  await office.getByRole("button", { name: "Reset two-step sign-in" }).click();
  if (process.env.SHOTS) await office.screenshot({ path: `${process.env.SHOTS}/reset-${test.info().project.name}.png` });
  await office.getByRole("dialog").getByRole("button", { name: "Reset two-step sign-in" }).click();
  await toast(office, "Two-step sign-in is reset.");
  await expect(office.getByRole("button", { name: "Reset two-step sign-in" })).toHaveCount(0);
  await office.context().close();

  await page.goto("/account"); // the lost phone is signed out, and the password alone is enough again
  await expect(page).toHaveURL(/\/login/);
  await signIn(page, "worker");
});
