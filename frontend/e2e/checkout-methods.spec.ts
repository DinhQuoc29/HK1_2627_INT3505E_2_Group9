import { expect, test } from "@playwright/test";

test("checkout discards a saved demo confirmation and offers only COD and VNPay", async ({ page }) => {
  const key = "emarket:checkout:42";
  await page.addInitScript((key) => {
    sessionStorage.setItem(key, JSON.stringify({ body: { payment_method: "simulated" } }));
  }, key);
  await page.route("**/api/v1/auth/tokens", route => route.fulfill({ json: {
    user: { id: "42", full_name: "Checkout Buyer", role: "buyer", email: "buyer@example.com", google_linked: false },
    access_token: "test", token_type: "Bearer", expires_in: 3600,
  } }));
  await page.route("**/api/v1/notifications**", route => route.fulfill({ json: { items: [], unread_count: 0 } }));
  await page.route("**/api/v1/cart", route => route.fulfill({ json: {
    groups: [{
      shop: { id: "1", name: "Test shop", province_code: "HN" },
      items: [{
        product_id: "1", name: "Hat", primary_image_url: null, quantity: 1, available_quantity: 2,
        availability: "available", unit_price_vnd: "100000", line_total_vnd: "100000",
      }],
      subtotal_vnd: "100000", cod_shipping_fee_vnd: "15000", cod_total_vnd: "115000",
    }],
    subtotal_vnd: "100000", cod_total_vnd: "115000",
  } }));

  await page.goto("/checkout");
  await expect(page.getByRole("radio")).toHaveCount(2);
  await expect(page.getByRole("radio", { name: /Cash on delivery/ })).toBeChecked();
  await expect(page.getByRole("button", { name: "Place COD order" })).toBeVisible();
  expect(await page.evaluate(key => sessionStorage.getItem(key), key)).toBeNull();
  await page.getByRole("radio", { name: /VNPay sandbox/ }).check();
  await expect(page.getByRole("button", { name: "Continue to VNPay sandbox" })).toBeVisible();
  await expect(page.getByText(/Total to pay at VNPay sandbox/)).toContainText("115,000");
});
