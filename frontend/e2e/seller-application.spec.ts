import { expect, test } from "@playwright/test";

test("buyer applies, admin approves, and the seller keeps buyer navigation", async ({ page }) => {
  let role: "buyer" | "admin" | "seller" = "buyer";
  let application: Record<string, unknown> | undefined;
  const profile = () => ({ id: role === "admin" ? "2" : "1", full_name: role === "admin" ? "Admin" : "Buyer",
    email: `${role}@example.com`, role, google_linked: false });

  await page.route("**/api/v1/auth/tokens", route => route.fulfill({ json: {
    user: profile(), access_token: "test", token_type: "Bearer", expires_in: 3600,
  } }));
  await page.route("**/api/v1/users/me", route => route.fulfill({ json: profile() }));
  await page.route("**/api/v1/notifications**", route => route.fulfill({ json: { items: [], unread_count: 0 } }));
  await page.route("**/api/v1/cart", route => route.fulfill({ json: { groups: [], subtotal_vnd: "0", cod_total_vnd: "0" } }));
  await page.route("**/api/v1/seller-applications/me", route => route.fulfill({ json: {
    items: application ? [application] : [],
  } }));
  await page.route("**/api/v1/seller-applications", async route => {
    const input = route.request().postDataJSON();
    application = { ...input, id: "9", user_id: "1", applicant_name: "Buyer", applicant_email: "buyer@example.com",
      status: "pending", created_at: new Date().toISOString(), reviewed_at: null, reviewed_by: null,
      rejection_reason: null, shop_id: null };
    await route.fulfill({ status: 201, json: application });
  });
  await page.route("**/api/v1/admin/seller-applications?status=pending", route => route.fulfill({ json: {
    items: application?.status === "pending" ? [application] : [],
  } }));
  await page.route("**/api/v1/admin/seller-applications/9/approve", async route => {
    application = { ...application, status: "approved", shop_id: "12", reviewed_at: new Date().toISOString(),
      reviewed_by: "2" };
    await route.fulfill({ json: application });
  });

  await page.goto("/seller/apply");
  await page.getByLabel("Shop name").fill("Book Shop");
  await page.getByLabel("Shop URL name").fill("book-shop");
  await page.getByLabel("Province code").fill("HN");
  await page.getByLabel("Contact phone").fill("+84912345678");
  await page.getByRole("button", { name: "Submit application" }).click();
  await expect(page.getByRole("heading", { name: "Application pending" })).toBeVisible();

  role = "admin";
  await page.goto("/admin/applications");
  await expect(page.getByText("Book Shop", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Approve and create shop" }).click();
  await expect(page.getByText("No applications in this status.")).toBeVisible();

  role = "seller";
  await page.goto("/seller/apply");
  await expect(page.getByRole("heading", { name: "Application approved" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Seller center" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Orders", exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link", { name: "Cart" })).toBeVisible();
});
