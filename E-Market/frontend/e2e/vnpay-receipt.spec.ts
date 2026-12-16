import { expect, test } from "@playwright/test";

test("buyer confirms a shipped VNPay order and can request a return", async ({ page }) => {
  await page.route("**/api/v1/auth/tokens", route => route.fulfill({ json: {
    user: { id: "42", full_name: "Checkout Buyer", role: "buyer", email: "buyer@example.com", google_linked: false },
    access_token: "test", token_type: "Bearer", expires_in: 3600,
  } }));
  await page.route("**/api/v1/notifications**", route => route.fulfill({ json: { items: [], unread_count: 0 } }));
  let status: "shipping" | "delivered" = "shipping";
  const order = () => ({
    order_id: "777", checkout_id: "99", status,
    shop: { id: "4", name: "Test shop", province_code: "HN" },
    payment_method: "vnpay", placed_at: "2026-12-15T10:00:00Z",
    confirmed_at: null, dispatched_at: "2026-12-15T10:10:00Z",
    delivered_at: status === "delivered" ? "2026-12-15T10:20:00Z" : null,
    cancelled_at: null, carrier_name: null, tracking_number: null,
    allocation: { amount_vnd: "100000", reversed_at: null }, cod_payment: null,
    delivery: { recipient_name: "Checkout Buyer", recipient_phone: "0901234567",
      address_line: "12 Demo Street", ward: "Ward", district: "District", province_code: "HN" },
    items: [{ product_id: "1", purchased_name: "Hat", unit_price_vnd: "100000",
      quantity: 1, line_total_vnd: "100000" }],
  });
  await page.route(/\/api\/v1\/orders\/777(?:\/.*)?$/, route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/confirm-receipt")) {
      status = "delivered";
      return route.fulfill({ json: order() });
    }
    if (path.endsWith("/cases")) return route.fulfill({ json: { items: [] } });
    if (path.endsWith("/reviews")) return route.fulfill({ json: { items: [] } });
    return route.fulfill({ json: order() });
  });

  await page.goto("/orders/777");
  await expect(page.getByRole("button", { name: "Confirm receipt" })).toBeEnabled();
  await expect(page.getByRole("heading", { name: "Report a missing delivery" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm receipt" }).click();
  await page.getByRole("button", { name: "Yes, I received it" }).click();
  await expect(page.getByRole("heading", { name: "Request a return within 7 days" })).toBeVisible();
  await expect(page.locator(".badge-delivered")).toBeVisible();
});
