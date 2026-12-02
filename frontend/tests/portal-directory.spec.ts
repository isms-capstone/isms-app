import { expect, test } from "@playwright/test";

async function products(page: import("@playwright/test").Page) {
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      json: {
        products: [
          { key: "geta", name: "GETA", ready: true },
          { key: "logbook", name: "Logbook", ready: false },
        ],
      },
    }),
  );
}

test("Product password login replaces email links", async ({ page }) => {
  await products(page);
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({
      json: {
        name: "Customer",
        organization: "School",
        product: "GETA",
        products: [{ id: 1, name: "GETA" }],
        scope: "own",
        systems: [],
      },
    }),
  );
  await page.route("**/api/portal/self/announcements", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/portal/self/me/cases?*", (route) =>
    route.fulfill({ json: [] }),
  );
  let submitted: unknown;
  await page.route("**/api/portal/auth/login", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto("/portal/login?product=geta");
  await expect(
    page.getByRole("heading", { name: "ศูนย์ช่วยเหลือ GETA" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }),
  ).toHaveCount(0);
  await page
    .getByRole("textbox", { name: "ชื่อผู้ใช้", exact: true })
    .fill("same-user");
  await page.locator('input[type="password"]').fill("test-only-password");
  await page.getByRole("button", { name: "เข้าสู่ระบบ", exact: true }).click();
  await expect(page).toHaveURL(/\/portal$/);
  expect(submitted).toEqual({
    product: "geta",
    username: "same-user",
    password: "test-only-password",
  });
});

test("Wrong password shows error and clears password field", async ({
  page,
}) => {
  await products(page);
  await page.route("**/api/portal/auth/login", (route) =>
    route.fulfill({
      status: 401,
      json: { detail: "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง" },
    }),
  );
  await page.goto("/portal/login?product=geta");
  await page
    .getByRole("textbox", { name: "ชื่อผู้ใช้", exact: true })
    .fill("same-user");
  await page.locator('input[type="password"]').fill("wrong-password");
  await page.getByRole("button", { name: "เข้าสู่ระบบ", exact: true }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "รหัสผ่านไม่ถูกต้อง" }),
  ).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveValue("");
  await expect(page).toHaveURL(/product=geta/);
});

test("Unconnected Product remains visible but cannot log in", async ({
  page,
}) => {
  await products(page);
  await page.goto("/portal/login?product=logbook");
  await expect(
    page.getByRole("heading", { name: "ศูนย์ช่วยเหลือ Logbook" }),
  ).toBeVisible();
  await expect(page.getByRole("status")).toContainText(
    "กำลังเตรียมเปิดให้บริการ",
  );
  await expect(
    page.getByRole("button", { name: "เข้าสู่ระบบ", exact: true }),
  ).toBeDisabled();
});

test("Changing selected Product clears credentials", async ({ page }) => {
  await products(page);
  await page.goto("/portal/login?product=geta");
  await page
    .getByRole("textbox", { name: "ชื่อผู้ใช้", exact: true })
    .fill("same-user");
  await page.locator('input[type="password"]').fill("test-only-password");
  await page
    .locator('select[aria-label="ผลิตภัณฑ์"]')
    .selectOption("logbook", { force: true });
  await expect(page.locator('input[type="password"]')).toHaveValue("");
  await expect(
    page.getByRole("textbox", { name: "ชื่อผู้ใช้", exact: true }),
  ).toHaveValue("");
});

test("Old email link cannot show a redemption form", async ({ page }) => {
  await products(page);
  await page.goto("/portal/login?token=old-magic-link");
  await expect(
    page.getByRole("alert").filter({ hasText: "ลิงก์อีเมลเดิมไม่ใช้แล้ว" }),
  ).toBeVisible();
  await expect(page.locator('form[action="/portal/login/verify"]')).toHaveCount(
    0,
  );
});

test("Public status page returns directly to login", async ({ page }) => {
  await products(page);
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({ status: 401, json: { detail: "Sign in" } }),
  );
  await page.route("**/api/portal/self/announcements", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.goto("/portal/status");
  await page.getByRole("link", { name: "กลับหน้าเข้าสู่ระบบ" }).click();
  await expect(
    page.getByRole("heading", { name: "เข้าสู่ศูนย์ช่วยเหลือลูกค้า" }),
  ).toBeVisible();
});

test("Development Demo accepts registry email without Product password", async ({
  page,
}) => {
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      json: {
        demo_enabled: true,
        products: [{ key: "product-1", name: "EXAMPLUS", ready: false }],
      },
    }),
  );
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({
      json: {
        name: "Demo",
        organization: "School",
        scope: "own",
        product: "EXAMPLUS",
        products: [{ id: 1, name: "EXAMPLUS" }],
        systems: [],
        demo: true,
      },
    }),
  );
  await page.route("**/api/portal/self/announcements", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/portal/self/me/cases?*", (route) =>
    route.fulfill({ json: [] }),
  );
  let submitted: unknown;
  await page.route("**/api/portal/auth/demo", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto("/portal/login?product=product-1");
  await page
    .getByRole("textbox", { name: "อีเมลผู้ติดต่อ", exact: true })
    .fill("demo@example.org");
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await page
    .getByRole("button", { name: "ทดลองเข้า Portal", exact: true })
    .click();
  await expect(page).toHaveURL(/\/portal$/);
  expect(submitted).toEqual({
    product: "product-1",
    email: "demo@example.org",
  });
  await expect(
    page.getByRole("status").filter({ hasText: "โหมด Demo สำหรับพัฒนา" }),
  ).toBeVisible();
});
