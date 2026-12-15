import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

const password = process.env.E2E_DEMO_PASSWORD ?? "emarket-demo-2026";
const origin = new URL(process.env.E2E_BASE_URL ?? "http://127.0.0.1:5174").origin;

test("buyer, seller, and buyer complete a COD return in the browser", async ({ browser, request }) => {
  if (process.env.E2E_DATABASE_NAME !== "emarket_browser_test") {
    throw new Error("Set E2E_DATABASE_NAME=emarket_browser_test and point the API at that isolated database.");
  }

  const login = await request.post("/api/v1/auth/sessions", {
    headers: { Origin: origin },
    data: { email: "buyer@example.com", password },
  });
  expect(login.ok()).toBeTruthy();
  const token = (await login.json()).access_token as string;
  const headers = { Authorization: `Bearer ${token}`, Origin: origin };
  const catalog = await request.get("/api/v1/products?limit=1");
  expect(catalog.ok()).toBeTruthy();
  const product = (await catalog.json()).items[0];
  const added = await request.post("/api/v1/cart/items", { headers, data: { product_id: product.id, quantity: 1 } });
  expect(added.ok()).toBeTruthy();
  const cart = await added.json();
  const receiptResponse = await request.post("/api/v1/checkouts", { headers, data: {
    confirmation_key: randomUUID(),
    payment_method: "cod",
    items: cart.groups.flatMap((group: any) => group.items.map((item: any) => ({
      product_id: item.product_id, quantity: item.quantity, unit_price_vnd: item.unit_price_vnd,
    }))),
    shipping_fees: cart.groups.map((group: any) => ({
      shop_id: group.shop.id, shipping_fee_vnd: group.cod_shipping_fee_vnd,
    })),
    delivery: { recipient_name: "Browser Buyer", recipient_phone: "0912345678",
      address_line: "12 Test Street", ward: "Test Ward", district: "Test District", province_code: "01" },
  } });
  expect(receiptResponse.status(), await receiptResponse.text()).toBe(201);
  const receipt = await receiptResponse.json();
  const orderId = receipt.orders[0].shop_order_id as string;
  const shopId = receipt.orders[0].shop_id as string;

  const buyerContext = await browser.newContext();
  const sellerContext = await browser.newContext();
  try {
    const buyer = await buyerContext.newPage();
    await buyer.goto("/sign-in");
    await buyer.getByLabel("Email").fill("buyer@example.com");
    await buyer.getByLabel("Password").fill(password);
    await buyer.getByRole("button", { name: "Sign in" }).click();
    await expect(buyer).toHaveURL(/\/catalog$/);
    await buyer.goto(`/orders/${orderId}`);
    await expect(buyer.getByRole("heading", { name: "Delivery and return cases" })).toBeVisible();

    const seller = await sellerContext.newPage();
    await seller.goto("/sign-in");
    await seller.getByLabel("Email").fill("demo.catalog.sach-va-van-phong-pham@example.invalid");
    await seller.getByLabel("Password").fill(password);
    await seller.getByRole("button", { name: "Sign in" }).click();
    await expect(seller).toHaveURL(/\/seller$/);
    await seller.goto("/notifications");
    const newOrderNotice = seller.locator(".notification-item").filter({ hasText: `Order #${orderId}` });
    await expect(newOrderNotice).toContainText("New order placed");
    await newOrderNotice.click();
    await expect(seller).toHaveURL(new RegExp(`/seller/orders/${orderId}\\?shop=${shopId}$`));
    await seller.getByRole("button", { name: "Confirm COD order" }).click();
    const dispatch = seller.getByRole("button", { name: "Mark as dispatched" });
    await expect(dispatch).toBeEnabled();
    await expect(seller.getByLabel("Carrier")).toHaveCount(0);
    await expect(seller.getByLabel("Tracking number")).toHaveCount(0);
    const dispatchRequest = seller.waitForRequest(req => req.url().endsWith("/dispatch") && req.method() === "POST");
    await dispatch.click();
    expect((await dispatchRequest).postData()).toBeNull();
    await expect(seller.getByLabel("COD collection reference")).toHaveCount(0);
    await buyer.reload();
    const confirmReceipt = buyer.getByRole("button", { name: "Confirm receipt" });
    await expect(confirmReceipt).toBeDisabled();
    await expect(buyer.getByText(/Waiting for the seller to record/)).toBeVisible();
    await expect(buyer.getByRole("button", { name: "Send to admin" })).toBeEnabled();

    const collectionRequest = seller.waitForRequest(req =>
      req.url().endsWith("/record-collection") && req.method() === "POST");
    await seller.getByRole("button", { name: "Record COD collected" }).click();
    expect((await collectionRequest).postData()).toBeNull();

    await expect(seller.getByText(/Waiting for the buyer to confirm receipt/)).toBeVisible();
    await buyer.bringToFront();
    await expect(confirmReceipt).toBeEnabled({ timeout: 12000 });
    await expect(buyer.getByText(/Waiting for the seller to record/)).toHaveCount(0);
    await confirmReceipt.click();
    await buyer.getByRole("button", { name: "Yes, I received it" }).click();
    await expect(buyer.getByRole("heading", { name: "Request a return within 7 days" })).toBeVisible();
    await buyer.getByLabel("Details").fill("The item arrived damaged in its box.");
    await buyer.getByRole("button", { name: "Request return" }).click();
    await expect(buyer.getByText("Return request", { exact: false }).first()).toBeVisible();

    await seller.reload();
    await seller.getByLabel("Reason", { exact: true }).fill("Damage verified by photo");
    await seller.getByRole("button", { name: "Save decision" }).click();
    await seller.getByRole("button", { name: "Mark parcel returned" }).click();
    await seller.getByLabel("Verified refund reference").fill(`REFUND-${orderId}`);
    await seller.getByRole("button", { name: "Record manual refund" }).click();
    await expect(seller.getByText(`REFUND-${orderId}`)).toBeVisible();

    await buyer.goto("/notifications");
    await expect(buyer.getByRole("heading", { name: "Notifications" })).toBeVisible();
    const refundNotice = buyer.locator(".notification-item").filter({ hasText: `Order #${orderId}` })
      .filter({ hasText: "Manual refund recorded" });
    await expect(refundNotice).toBeVisible();
    await refundNotice.click();
    await expect(buyer).toHaveURL(new RegExp(`/orders/${orderId}$`));
    await expect(buyer.getByText(`REFUND-${orderId}`)).toBeVisible();
  } finally {
    await buyerContext.close();
    await sellerContext.close();
  }
});
