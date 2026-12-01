import { expect, test } from "@playwright/test";

test("Product selection requests a link without a password and preserves product context", async ({
  page,
}, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      json: {
        products: [
          { key: "geta", name: "GETA" },
          { key: "logbook", name: "Logbook" },
        ],
        registry_login: false,
      },
    }),
  );
  let submitted: unknown;
  await page.route("**/api/portal/auth/link", (route) => {
    submitted = route.request().postDataJSON();
    return route.fulfill({
      status: 202,
      json: {
        message:
          "หากบัญชีนี้มีสิทธิ์ใช้งาน เราจะส่งลิงก์ไปยังอีเมลที่ลงทะเบียน",
      },
    });
  });
  await page.goto("/portal/login?product=geta");
  await expect(
    page.getByRole("heading", { name: "ศูนย์ช่วยเหลือ GETA" }),
  ).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await page
    .getByRole("textbox", { name: "ชื่อผู้ใช้หรืออีเมลของผลิตภัณฑ์" })
    .fill("same-user");
  await page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }).click();
  await expect(page.getByRole("status")).toContainText("อีเมลที่ลงทะเบียน");
  expect(submitted).toEqual({ product: "geta", login: "same-user" });
  await expect(
    page.getByRole("link", { name: "เปิดลิงก์เข้าสู่ระบบ" }),
  ).toHaveCount(0);
  await page.screenshot({
    path: testInfo.outputPath("portal-login-mobile.png"),
    fullPage: true,
  });
});

test("Invalid product URL cannot submit a link, directory outages are explained", async ({
  page,
}) => {
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      json: {
        products: [{ key: "geta", name: "GETA" }],
        registry_login: false,
      },
    }),
  );
  await page.goto("/portal/login?product=unknown");
  await expect(
    page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }),
  ).toBeDisabled();
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      status: 503,
      json: {
        detail: "เชื่อมต่อระบบผลิตภัณฑ์ไม่ได้ชั่วคราว กรุณาลองใหม่ภายหลัง",
      },
    }),
  );
  await page.reload();
  await expect(
    page.getByRole("alert").filter({ hasText: "กรุณาลองใหม่ภายหลัง" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }),
  ).toBeDisabled();
});

test("Portal displays selected Product and sends distinct status filters", async ({
  page,
}) => {
  await page.route("**/api/portal/self/me", (route) =>
    route.fulfill({
      json: {
        name: "Customer",
        organization: "School",
        scope: "own",
        product: "GETA",
        systems: [],
      },
    }),
  );
  await page.route("**/api/portal/self/announcements", (route) =>
    route.fulfill({ json: [] }),
  );
  const filters: string[] = [];
  await page.route("**/api/portal/self/me/cases?*", (route) => {
    filters.push(
      new URL(route.request().url()).searchParams.get("status") || "",
    );
    return route.fulfill({ json: [] });
  });
  await page.goto("/portal");
  await expect(page.getByText("ศูนย์ช่วยเหลือ GETA")).toBeVisible();
  await expect.poll(() => filters).toContain("open");
  await page.getByText("แก้ไขแล้ว", { exact: true }).click();
  await expect.poll(() => filters).toContain("resolved");
  await page.getByText("ปิดเคสแล้ว", { exact: true }).click();
  await expect.poll(() => filters).toContain("closed");
});

test("Unconnected Products have separate planned Portal pages without granting access", async ({
  page,
}) => {
  await page.route("**/api/portal/auth/products", (route) =>
    route.fulfill({
      json: {
        products: [
          { key: "product-1", name: "GETA", ready: false },
          { key: "product-2", name: "Logbook", ready: false },
        ],
        registry_login: true,
      },
    }),
  );
  let requests = 0;
  await page.route("**/api/portal/auth/link", (route) => {
    requests++;
    return route.fulfill({ status: 500, json: {} });
  });
  await page.goto("/portal/login");
  await expect(
    page.getByRole("heading", {
      name: "เลือกผลิตภัณฑ์ที่ต้องการความช่วยเหลือ",
    }),
  ).toBeVisible();
  await page.screenshot({ path: "test-results/portal-product-selection.png", fullPage: true });
  await page.getByRole("link", { name: "เปิด Portal GETA" }).click();
  await expect(page).toHaveURL(/product=product-1/);
  await expect(
    page.getByRole("heading", { name: "ศูนย์ช่วยเหลือ GETA" }),
  ).toBeVisible();
  await expect(page.getByRole("status")).toContainText(
    "กำลังเตรียมเปิดให้บริการ",
  );
  await expect(
    page.getByRole("button", { name: "ส่งลิงก์เข้าสู่ระบบ" }),
  ).toBeDisabled();
  await page.getByRole("link", { name: "เลือกผลิตภัณฑ์อื่น" }).click();
  await page.getByRole("link", { name: "เปิด Portal Logbook" }).click();
  await expect(
    page.getByRole("heading", { name: "ศูนย์ช่วยเหลือ Logbook" }),
  ).toBeVisible();
  expect(requests).toBe(0);
  await page.screenshot({ path: "test-results/portal-product-preview.png", fullPage: true });
});
