import { expect, test, type Browser, type Page } from "@playwright/test";

const run = Date.now().toString(36);
const PASSWORD = "correct-horse-9";

async function signUp(page: Page, name: string, email: string) {
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
}

async function newPerson(browser: Browser) {
  const context = await browser.newContext();
  return context.newPage();
}

test("a company goes from nothing to a working team", async ({ page, browser }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));

  // Signed-out visitors are sent to sign in, and form errors are explained.
  await page.goto("/w/anything");
  await expect(page).toHaveURL(/\/login\?next=/);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Enter your password.")).toBeVisible();

  await page.goto("/signup");
  await signUp(page, "Olive Owner", `olive-${run}@example.com`);
  await expect(page.getByRole("heading", { name: "Set up your workspace" })).toBeVisible();
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByText("Enter your company's name.")).toBeVisible();
  await page.getByLabel("Company name").fill(`Test ${run}`);
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: /Olive/ })).toBeVisible();
  await expect(page.getByText("Nothing is waiting on you.")).toBeVisible();

  await page.getByRole("link", { name: "Create departments" }).click();
  await page.getByRole("button", { name: "Create department" }).click();
  await page.getByLabel("Name").fill("Sales");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByText("0 people")).toBeVisible();

  // Invite: a typo is caught, then a link is issued without pretending an email was sent.
  const invited = `max-${run}@example.com`;
  await page.getByRole("button", { name: "Invite people" }).click();
  await page.getByLabel("Email addresses").fill("not-an-email");
  await page.getByRole("button", { name: "Create invitations" }).click();
  await expect(page.getByText("Check not-an-email.")).toBeVisible();
  await page.getByLabel("Email addresses").fill(invited);
  await page.getByLabel("Role").selectOption("manager");
  await page.getByLabel("Department (optional)").selectOption({ label: "Sales" });
  await page.getByRole("button", { name: "Create invitations" }).click();
  await expect(page.getByText(/Email isn't set up/)).toBeVisible();
  const link = (await page.getByRole("button", { name: `Copy link for ${invited}` }).getAttribute("data-link"))!;
  await page.getByRole("button", { name: "Done" }).click();

  // The invited person joins from their own browser.
  const max = await newPerson(browser);
  await max.goto(link);
  await expect(max.getByRole("heading", { name: `Join Test ${run}` })).toBeVisible();
  await max.getByRole("link", { name: "Create an account" }).click();
  await expect(max.getByLabel("Work email")).toHaveValue(invited);
  await signUp(max, "Max Manager", invited);
  await max.getByLabel("Your job title").fill("Sales lead");
  await max.getByRole("button", { name: "Join workspace" }).click();
  await expect(max.getByRole("heading", { name: /Max/ })).toBeVisible();

  // Managers don't get the owner's controls.
  await max.getByRole("link", { name: "Company settings" }).click();
  await expect(max.getByText("Only people who manage the workspace can change this.")).toBeVisible();
  await expect(max.getByRole("tab", { name: "Audit log" })).toHaveCount(0);

  // The owner grants a permission; it takes effect for the manager.
  await page.getByRole("link", { name: "Company settings" }).click();
  await page.getByRole("tab", { name: "Roles" }).click();
  await page.getByRole("switch", { name: "Manager: View the audit log" }).click();
  await expect(page.getByText("Manager permissions saved")).toBeVisible();
  await max.reload();
  await max.getByRole("tab", { name: "Audit log" }).click();
  await expect(max.getByText("Changed what the manager role can do")).toBeVisible();

  // Policies persist.
  await page.getByRole("tab", { name: "Policies" }).click();
  await page.getByLabel("Meeting transcripts").selectOption("90");
  await page.getByRole("button", { name: "Save policies" }).click();
  await expect(page.getByText("Policies saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Meeting transcripts")).toHaveValue("90");

  // Suspending ends access immediately.
  await page.getByRole("link", { name: "Team" }).click();
  await page.getByRole("button", { name: "Manage Max Manager" }).click();
  await page.getByRole("menuitem", { name: "Suspend access" }).click();
  await page.getByRole("button", { name: "Suspend access" }).click();
  await expect(page.getByText("Suspended", { exact: true })).toBeVisible();
  await max.reload();
  await expect(max.getByRole("heading", { name: "You don't have access to this workspace" })).toBeVisible();

  // Signing out really signs out.
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  expect(errors.filter((e) => !/401/.test(e))).toEqual([]);
});

test("sign-in can't be used to redirect somewhere else", async ({ page }) => {
  await page.goto("/login?next=//evil.example&email=asha@northbeam.example");
  await page.getByLabel("Password").fill("wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("That email and password don't match an account.")).toBeVisible();
  await page.getByLabel("Password").fill("punct-demo");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/localhost.*\/w\/northbeam/);
});
