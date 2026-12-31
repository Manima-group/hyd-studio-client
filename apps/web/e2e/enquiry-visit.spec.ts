import { expect, test, type Page } from "@playwright/test";

import { apiAs, signIn } from "./helpers";

// 1x1 PNG
const PHOTO = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const shot = (page: Page, name: string) => (process.env.E2E_SHOTS ? page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true }) : undefined);

/** Wall-clock value for a datetime-local input, a few minutes ago so that the visit is on today's list. */
function justNow(): string {
  const d = new Date(Date.now() - 2 * 60000);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

test("a lead goes from enquiry, through an assigned site visit, to a project", async ({ page, browser }, info) => {
  const lead = `Sample Lead ${info.project.name}`;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));

  // The owner adds the enquiry and assigns the visit to the site supervisor.
  await signIn(page);
  await page.goto("/enquiries");
  await page.getByRole("link", { name: "New enquiry" }).first().click();
  await page.getByLabel("Name *").fill(lead);
  await page.getByLabel("Phone").fill("+91 00000 33333");
  await page.getByLabel("Requirements").fill("2BHK full interiors");
  await page.getByLabel("Site address").fill("Plot 7, Sample City");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: lead });
  await expect(dialog.getByRole("button", { name: "Start the project" })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Set exact location" }).click();
  await dialog.getByLabel("Map link or coordinates").fill("not a map link");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Paste a link to the exact place").first()).toBeVisible();
  await dialog.getByLabel("Map link or coordinates").fill("https://maps.google.com/?q=17.4401,78.3489");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog.getByText("Exact location saved")).toBeVisible();
  await dialog.getByLabel("When *").fill(justNow());
  const assignee = dialog.getByLabel("Assign to *");
  await assignee.selectOption({ value: await assignee.locator("option", { hasText: "Site Supervisor" }).first().getAttribute("value") ?? "" });
  await expect(dialog.getByLabel("Address", { exact: true })).toHaveValue("Plot 7, Sample City");
  await dialog.getByLabel("Priority").selectOption("urgent");
  await shot(page, `${info.project.name}-1-schedule`);
  await dialog.getByRole("button", { name: "Schedule site visit" }).click();
  await expect(dialog.getByText("Scheduled", { exact: true })).toBeVisible();

  // The supervisor finds it on today's list and carries it out.
  const site = await (await browser.newContext({ ...info.project.use, geolocation: { latitude: 17.44, longitude: 78.35 }, permissions: ["geolocation"] })).newPage();
  site.on("pageerror", (e) => errors.push(e.message));
  await signIn(site, "supervisor");
  await expect(site.getByRole("link", { name: "Enquiries" })).toHaveCount(0);
  await shot(site, `${info.project.name}-2-todo`);
  await expect(site.getByRole("link", { name: `Directions: ${lead}` })).toHaveAttribute("href", /destination=17\.4401,78\.3489$/);
  await site.getByRole("link", { name: `Site visit: ${lead}` }).click();
  await expect(site.getByRole("link", { name: "Directions" })).toBeVisible();
  await site.getByRole("button", { name: "Start visit" }).click();
  await expect(site.getByText("Does the client agree")).toBeVisible();
  await expect(site.getByRole("button", { name: "Add room" })).toHaveCount(0);
  await site.getByRole("button", { name: "Client approved" }).click();
  await expect(site.getByRole("button", { name: "Submit for approval" })).toBeDisabled();
  const adding = site.getByRole("form", { name: "Add room" });
  await adding.getByLabel("Room *").fill("Living room");
  await adding.getByLabel("Length (ft) *").fill("12");
  await adding.getByLabel("Length (in)").fill("6");
  await adding.getByLabel("Width (ft) *").fill("10");
  await expect(adding.getByRole("status")).toHaveText("Floor area: 125 sq ft · 13.89 sq yd · 11.61 sq m");
  await adding.locator("input[type=file]").setInputFiles({ name: "wall.png", mimeType: "image/png", buffer: PHOTO });
  await adding.getByRole("button", { name: "Add room" }).click();
  const living = site.getByRole("region", { name: "Living room" });
  await expect(living.getByText("Photos: 1")).toBeVisible();
  // A second room, in metres, without photos at first.
  await adding.getByLabel("Room *").fill("Kitchen");
  await adding.getByLabel("Measured in").selectOption("m");
  await adding.getByLabel("Length (m) *").fill("4");
  await adding.getByLabel("Width (m) *").fill("3");
  await adding.getByRole("button", { name: "Add room" }).click();
  const kitchen = site.getByRole("region", { name: "Kitchen" });
  await expect(kitchen.getByText("4 m × 3 m")).toBeVisible();
  await expect(site.getByText("No photos yet for: Kitchen")).toBeVisible();
  await kitchen.getByLabel("Add photos: Kitchen").setInputFiles({ name: "sink.png", mimeType: "image/png", buffer: PHOTO });
  await expect(kitchen.getByText("Photos: 1")).toBeVisible();
  await expect(site.getByText("No photos yet for: Kitchen")).toHaveCount(0);
  // Correct the size, then name the photo, in the room's own details.
  await kitchen.getByRole("button", { name: "Edit: Kitchen" }).click();
  const box = site.getByRole("dialog");
  await box.getByLabel("Length (m) *").fill("5");
  await box.getByRole("button", { name: "Save" }).click();
  await expect(kitchen.getByText("5 m × 3 m")).toBeVisible();
  await living.getByRole("button", { name: "View: Living room" }).click();
  await box.getByRole("button", { name: "Edit photo" }).click();
  await box.getByLabel("Caption").fill("North wall");
  await box.getByRole("button", { name: "Save" }).click();
  await expect(box.getByText("North wall")).toBeVisible();
  await shot(site, `${info.project.name}-3b-room`);
  await box.getByRole("button", { name: "Close" }).first().click();
  expect(await site.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await site.getByLabel("Visit summary").fill("Ready for design");
  await shot(site, `${info.project.name}-3-on-site`);
  await site.getByRole("button", { name: "Submit for approval" }).click();
  await expect(site.getByText("Waiting for approval")).toBeVisible();
  await expect(site.getByRole("button", { name: "Approve visit" })).toHaveCount(0);

  // The owner is told, checks the photos and location, approves the visit, wins the lead and starts the project.
  await page.goto("/visits");
  const waiting = page.locator("[data-item]").filter({ hasText: lead });
  await expect(waiting.getByRole("link", { name: "Check and approve" })).toHaveAttribute("href", /\/visits\//);
  await shot(page, `${info.project.name}-4a-waiting`);
  await page.goto("/");
  await shot(page, `${info.project.name}-4-owner-dashboard`);
  await page.goto("/notifications");
  await shot(page, `${info.project.name}-5-notifications`);
  await expect(page.getByText("2 photos, 2 rooms measured").first()).toBeVisible();
  await page.getByRole("link", { name: "Site visit to approve" }).first().click();
  await expect(page.getByRole("img", { name: "North wall" })).toBeVisible();
  await expect(page.getByRole("link", { name: "See where the visit started" })).toHaveAttribute("href", /17\.44,78\.35/);
  await shot(page, `${info.project.name}-5b-approve`);
  await page.getByRole("button", { name: "Approve visit" }).click();
  await expect(page.getByText("Approved by Sample Owner")).toBeVisible();
  await site.goto("/notifications");
  await expect(site.getByText("Your site visit was approved").first()).toBeVisible();
  await site.context().close();

  // The approval leads to the quotation, in its own place in the menu, with the measured rooms filled in.
  await page.goto("/notifications");
  await page.getByRole("link", { name: "Site visit approved: prepare the quotation" }).first().click();
  await expect(page).toHaveURL(/\/quotations\?item=/);
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await expect(menu.getByRole("link", { name: /^Quotations.*pending$/ })).toBeVisible();
  await expect(page.locator("[data-found]")).toContainText(lead);
  const details = page.getByRole("region", { name: "Client and site details" });
  await expect(details.getByText("Plot 7")).toBeVisible();
  await expect(details.getByText("Living room").first()).toBeVisible();
  await expect.poll(() => details.locator("img").first().evaluate((x: HTMLImageElement) => x.naturalWidth)).toBeGreaterThan(0);
  await shot(page, `${info.project.name}-6a-quotations`);
  await page.getByRole("button", { name: `Prepare quotation: ${lead}` }).click();
  const ask = page.getByRole("dialog");
  await ask.getByRole("radio", { name: /^Without GST/ }).check(); // no rate is approved in this database yet
  await ask.getByLabel("Reason for no tax").fill("Test quotation");
  await ask.getByRole("button", { name: "20/80" }).click();
  await ask.getByRole("button", { name: "Create quotation and invoices" }).click();
  await expect(page.getByText("This is not a project yet.")).toBeVisible();
  await expect(page.getByText("12' 6\" x 10'")).toBeVisible();
  await expect(page.getByRole("tab")).toHaveCount(5);
  await expect(page.getByText("5 x 3 m")).toBeVisible();
  await expect(menu.getByRole("link", { name: /^Quotations/ })).toHaveAttribute("aria-current", "page");
  await shot(page, `${info.project.name}-6b-prepared`);
  await page.getByRole("button", { name: "Edit lines" }).click();
  const box2 = page.getByRole("dialog");
  await box2.getByRole("button", { name: "Add a part: Kitchen" }).click();
  await box2.getByRole("region", { name: "Kitchen" }).getByLabel("Part of the work *").last().fill("False ceiling");
  await shot(page, `${info.project.name}-6c-parts`);
  for (const rate of await box2.getByLabel(/^Rate/).all()) await rate.fill("1000");
  for (const tax of await box2.getByLabel("Tax").all()) await tax.selectOption({ index: 0 });
  await box2.getByRole("button", { name: "Save lines" }).click();
  await expect(page.getByText("False ceiling")).toBeVisible();
  await page.getByRole("button", { name: "Submit for review" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Submit for review" }).click();
  page.on("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Issue to client" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Issue to client" }).click();
  await expect(page.getByRole("link", { name: "PDF", exact: true })).toBeVisible();

  // The client opens the private link and approves, which wins the lead.
  const quoting = page.url().match(/projects\/([0-9a-f-]{36})/)![1];
  const api = await apiAs("owner");
  const grant = await api.post(`projects/${quoting}/access-grants`, { label: "E2E client", valid_days: 7 });
  await api.dispose();
  const client = await (await browser.newContext(info.project.use)).newPage();
  client.on("pageerror", (e) => errors.push(e.message));
  await client.goto(new URL(grant.access_url).pathname);
  await client.getByLabel("Access code").fill(grant.code);
  await client.getByRole("button", { name: "Open" }).click();
  await client.getByRole("tab", { name: "Quotations" }).click();
  await client.getByRole("button", { name: /^Approve/ }).click();
  await client.getByRole("dialog").getByRole("checkbox").check();
  await client.getByRole("dialog").getByRole("button", { name: /Approve|Confirm/ }).click();
  await expect(client.getByRole("button", { name: /^Approve/ })).toHaveCount(0);
  await client.context().close();

  await page.reload();
  await expect(page.getByText("The client approved the quotation.")).toBeVisible();
  await page.getByRole("link", { name: "Start the project" }).click();
  await dialog.getByLabel("Project name *").fill(`${lead} interiors`);
  await shot(page, `${info.project.name}-6-won`);
  await dialog.getByRole("button", { name: "Start the project" }).click();
  await expect(page).toHaveURL(/\/projects\//);
  await expect(page.getByRole("link", { name: "Directions" }).first()).toHaveAttribute("href", /destination=17\.4401,78\.3489$/);
  await shot(page, `${info.project.name}-7-project`);
  await page.getByRole("tab", { name: "Planning" }).click();
  await expect(page.getByText("Living room").first()).toBeVisible();
  expect(errors).toEqual([]);
});
