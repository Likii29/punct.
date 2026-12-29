import { expect, test, type Browser, type Page } from "@playwright/test";

// Uses the demo company. Run dev/db.sh and dev/seed.py first for a clean start.
const run = Date.now().toString(36);

async function signIn(browser: Browser, who: string) {
  const context = await browser.newContext({ permissions: ["clipboard-read", "clipboard-write", "microphone", "camera"] });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text()));
  await page.goto("/login");
  await page.getByLabel("Email").fill(`${who}@northbeam.example`);
  await page.getByLabel("Password").fill("punct-demo");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Next meetings" })).toBeVisible();
  return { page, errors };
}
const go = (page: Page, name: string) => page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }).click();

test("two people talk, live, in two browsers", async ({ browser }) => {
  const asha = await signIn(browser, "asha");
  const mira = await signIn(browser, "mira");
  await go(asha.page, "Messages");
  await asha.page.getByRole("button", { name: "New conversation" }).click();
  await asha.page.getByLabel("Search teammates").fill("Mira");
  await asha.page.getByRole("radio", { name: /Mira Shah/ }).check();
  await asha.page.getByRole("button", { name: "Open conversation" }).click();
  await expect(asha.page.getByRole("heading", { name: "Mira Shah" })).toBeVisible();
  const text = `Hello from ${run}`;
  await asha.page.getByRole("textbox", { name: "Message" }).fill(text);
  await asha.page.keyboard.press("Enter");
  await expect(asha.page.getByText(text).last()).toBeVisible();

  // Mira gets it without reloading, sees Asha typing, and Asha sees it was read.
  await go(mira.page, "Messages");
  await mira.page.getByRole("link", { name: new RegExp(`Asha Menon.*${text}`) }).click();
  await expect(mira.page.locator("ol").getByText(text)).toBeVisible();
  await expect(mira.page.getByText("Online", { exact: true })).toBeVisible();
  await expect(asha.page.getByText("Read", { exact: true })).toBeVisible();
  await asha.page.getByRole("textbox", { name: "Message" }).pressSequentially("One more", { delay: 400 });
  await expect(mira.page.getByText("Asha Menon is typing…")).toBeVisible();
  await asha.page.getByRole("textbox", { name: "Message" }).fill("");

  await mira.page.locator("ol").getByText(text).hover();
  await mira.page.getByRole("button", { name: "Add a reaction" }).last().click();
  await mira.page.getByRole("menuitem", { name: "🎉" }).click();
  await expect(asha.page.getByRole("button", { name: "🎉 1" }).last()).toBeVisible();

  // Files, including one that isn't allowed.
  await asha.page.locator("input[type=file]").setInputFiles({ name: "brief.txt", mimeType: "text/plain", buffer: Buffer.from("notes") });
  await expect(asha.page.getByRole("button", { name: "Remove brief.txt" })).toBeVisible();
  await asha.page.getByRole("button", { name: "Send", exact: true }).click();
  const download = mira.page.waitForEvent("popup").catch(() => null);
  await mira.page.getByRole("link", { name: /brief.txt/ }).click();
  await download;
  await asha.page.locator("input[type=file]").setInputFiles({ name: "run.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") });
  await expect(asha.page.getByText("That type of file can't be shared here.")).toBeVisible();

  // Turn a message into a commitment for the person who wrote it.
  await asha.page.locator("ol").getByText(text).hover();
  await asha.page.getByRole("button", { name: "Edit", exact: true }).first().click();
  await asha.page.getByLabel("Edit message").fill(`${text}, edited`);
  await asha.page.getByRole("button", { name: "Save" }).click();
  await expect(mira.page.getByText(`${text}, edited`).last()).toBeVisible();
  expect([...asha.errors, ...mira.errors]).toEqual([]);
});

test("a promise from asking to full stop", async ({ browser }) => {
  const asha = await signIn(browser, "asha");
  const priya = await signIn(browser, "leila");
  const title = `Send the poster files ${run}`;
  await go(asha.page, "Promise Ledger");
  await asha.page.getByRole("button", { name: "Add commitment" }).first().click();
  await asha.page.getByLabel("What was promised").fill(title);
  await asha.page.getByLabel("Who will do it").selectOption({ label: "Leila Haddad" });
  const due = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
  await asha.page.getByLabel("Due (optional)").fill(`${due}T15:00`);
  await asha.page.getByRole("button", { name: "Ask them to confirm" }).click();
  await expect(asha.page.getByRole("heading", { name: title })).toBeVisible();
  await expect(asha.page.getByText("Needs confirmation")).toBeVisible();
  await expect(asha.page.getByRole("button", { name: "Confirm" })).toHaveCount(0);

  await go(priya.page, "Inbox");
  await priya.page.getByRole("link", { name: new RegExp(`Please confirm: ${title}`) }).click();
  await priya.page.getByRole("button", { name: "Confirm" }).click();
  await expect(asha.page.getByText("Confirmed", { exact: true })).toBeVisible(); // live
  await priya.page.getByRole("button", { name: "Reschedule" }).click();
  await priya.page.getByRole("textbox", { name: "New deadline" }).fill(`${due}T18:00`);
  await priya.page.getByRole("button", { name: "Reschedule" }).last().click();
  await expect(priya.page.getByText(/moved the deadline from/)).toContainText("6:00 PM");
  await priya.page.getByRole("button", { name: "Mark as done" }).click();
  await priya.page.getByLabel("Link to the finished work (optional)").fill("files.example.com/poster");
  await priya.page.getByRole("button", { name: "Mark as done" }).last().click();
  await expect(asha.page.getByText("Completed", { exact: true })).toBeVisible();
  await expect(asha.page.getByRole("link", { name: "https://files.example.com/poster" })).toBeVisible();
  expect([...asha.errors, ...priya.errors]).toEqual([]);
});

test("an appointment with someone outside the company", async ({ browser }) => {
  const { page, errors } = await signIn(browser, "asha");
  await go(page, "Calendar");
  await page.getByRole("button", { name: "New appointment" }).click();
  await page.getByLabel("Title").fill(`Intro ${run}`);
  await page.getByLabel("Guests outside the company (optional)").fill(`kay-${run}@example.com`);
  await page.getByRole("button", { name: "Find times when everyone is free" }).click();
  await page.locator("button[aria-pressed]").first().click();
  await page.getByRole("button", { name: "Create and invite" }).click();
  const link = (await page.getByRole("button", { name: /Copy link for kay/ }).getAttribute("data-link"))!;
  const guest = await (await browser.newContext()).newPage();
  await guest.goto(link);
  await expect(guest.getByRole("heading", { name: `Intro ${run}` })).toBeVisible();
  await guest.getByRole("button", { name: "Accept" }).click();
  await expect(guest.getByText(/You've accepted/)).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();
  await go(page, "Inbox");
  await expect(page.getByText(`kay-${run}@example.com accepted: Intro ${run}`).first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("meetings: schedule, enter the room, take notes", async ({ browser }) => {
  const { page } = await signIn(browser, "asha");
  await go(page, "Meetings");
  await page.getByRole("button", { name: "Start now" }).click();
  await page.getByLabel("Title").fill(`Standup ${run}`);
  await page.getByRole("button", { name: "Start meeting" }).click();
  await page.getByRole("link", { name: "Open meeting room" }).click();
  await page.getByRole("button", { name: "Start meeting" }).click();
  await expect(page.getByRole("button", { name: "Leave" })).toBeVisible();
  // Without a LiveKit server the room says so and stays usable; with one, video connects.
  await page.getByRole("button", { name: "Notes" }).click();
  await page.getByLabel("Note", { exact: true }).fill("Ship on Friday");
  await page.getByLabel("Type of note").selectOption("decision");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText("Ship on Friday")).toBeVisible();
  await page.getByRole("button", { name: "End for everyone" }).click();
  await expect(page.getByRole("heading", { name: "Decisions" })).toBeVisible();
});

test("search finds only what you can see", async ({ browser }) => {
  const mira = await signIn(browser, "mira");
  const leila = await signIn(browser, "leila");
  for (const [p, found] of [[mira, true], [leila, false]] as const) {
    await p.page.keyboard.press("Control+k");
    await p.page.getByLabel(/Search messages, meetings/).fill("pricing broken out");
    if (found) await expect(p.page.getByRole("button", { name: /Kestrel Foods campaign review/ }).first()).toBeVisible();
    else await expect(p.page.getByText(/Nothing found/)).toBeVisible();
  }
});
