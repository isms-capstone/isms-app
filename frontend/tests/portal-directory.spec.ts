import { expect, test } from "@playwright/test";

test("Shared login requests a link using only email", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let submitted: unknown;
  await page.route("**/api/portal/auth/link", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({
      status: 202,
      json: {
        message: "หากอีเมลนี้อยู่ในระบบ เราได้ส่งลิงก์เข้าสู่ระบบไปแล้ว",
      },
    });
  });
  await page.goto("/portal/login?product=old-product-link");
  await expect(
    page.getByRole("heading", { name: "เข้าสู่ศูนย์ช่วยเหลือลูกค้า" }),
  ).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await expect(page.locator("select")).toHaveCount(0);
  await page
    .getByRole("textbox", { name: "อีเมล", exact: true })
    .fill("customer@example.org");
  await page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }).click();
  await expect(page.getByRole("status")).toContainText("ส่งลิงก์");
  expect(submitted).toEqual({ email: "customer@example.org" });
  await page.screenshot({
    path: "test-results/portal-shared-login-mobile.png",
    fullPage: true,
  });
});

test("Login explains source outage without displaying membership", async ({
  page,
}) => {
  await page.route("**/api/portal/auth/link", (route) =>
    route.fulfill({
      status: 503,
      json: { detail: "ระบบไม่พร้อมชั่วคราว กรุณาลองใหม่ภายหลัง" },
    }),
  );
  await page.goto("/portal/login");
  await page
    .getByRole("textbox", { name: "อีเมล", exact: true })
    .fill("customer@example.org");
  await page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "กรุณาลองใหม่ภายหลัง" }),
  ).toBeVisible();
});

for (const single of [true, false]) {
  test(
    single
      ? "One Product is selected automatically after login"
      : "Multiple authorized Products can be filtered after login",
    async ({ page }) => {
      await page.route("**/api/portal/self/me", (route) =>
        route.fulfill({
          json: {
            name: "Customer",
            organization: "School",
            scope: "own",
            product: single ? "GETA" : null,
            products: single
              ? [{ id: 1, name: "GETA" }]
              : [
                  { id: 1, name: "GETA" },
                  { id: 2, name: "Logbook" },
                ],
            systems: [],
          },
        }),
      );
      await page.route("**/api/portal/self/announcements", (route) =>
        route.fulfill({ json: [] }),
      );
      const requests: string[] = [];
      await page.route("**/api/portal/self/me/cases?*", (route) => {
        requests.push(route.request().url());
        return route.fulfill({ json: [] });
      });
      await page.goto("/portal");
      if (single) {
        await expect(page.getByText("ศูนย์ช่วยเหลือ GETA")).toBeVisible();
        await expect
          .poll(() => requests.some((url) => url.includes("product_id=1")))
          .toBe(true);
      } else {
        const picker = page.getByRole("group", { name: "ผลิตภัณฑ์" });
        await expect(
          picker.getByRole("button", { name: "GETA", exact: true }),
        ).toBeVisible();
        await expect(
          picker.getByRole("button", { name: "Logbook", exact: true }),
        ).toBeVisible();
        await picker
          .getByRole("button", { name: "Logbook", exact: true })
          .click();
        await expect(
          picker.getByRole("button", { name: "Logbook", exact: true }),
        ).toHaveAttribute("aria-pressed", "true");
        await expect
          .poll(() => requests.some((url) => url.includes("product_id=2")))
          .toBe(true);
      }
      await page.getByText("แก้ไขแล้ว", { exact: true }).click();
      await expect
        .poll(() => requests.some((url) => url.includes("status=resolved")))
        .toBe(true);
    },
  );
}

test("Public status page has a direct return to shared login", async ({
  page,
}) => {
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({ status: 401, json: { detail: "Sign in" } }),
  );
  await page.route("**/api/portal/self/announcements", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.goto("/portal/login");
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "สถานะระบบ" })
    .click();
  await expect(page).toHaveURL(/\/portal\/status$/);
  await page.getByRole("link", { name: "กลับหน้าเข้าสู่ระบบ" }).click();
  await expect(
    page.getByRole("heading", { name: "เข้าสู่ศูนย์ช่วยเหลือลูกค้า" }),
  ).toBeVisible();
});

test("Signed-in status page retains case navigation", async ({ page }) => {
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({
      json: {
        name: "Customer",
        organization: "School",
        scope: "own",
        products: [],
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
  await page.goto("/portal/status");
  await page.getByRole("link", { name: "กลับไปเคสของฉัน" }).click();
  await expect(page.getByRole("heading", { name: "เคสของฉัน" })).toBeVisible();
});
