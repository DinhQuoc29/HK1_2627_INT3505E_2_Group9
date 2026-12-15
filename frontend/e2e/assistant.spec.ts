import { expect, test } from "@playwright/test";
import type { AssistantExchange, AssistantSession } from "../src/api/assistant";

test("signing in from a saved assistant link returns to that chat", async ({ page }) => {
  const chatId = "12345678-1234-4234-8234-123456789abc";
  const assistantUrl = `/assistant?session=${chatId}`;
  const accountSession = {
    user: { id: "42", full_name: "Assistant Buyer", role: "buyer", email: "buyer@example.com", google_linked: false },
    access_token: "test", token_type: "Bearer", expires_in: 3600,
  };
  const date = "2026-12-15T08:00:00Z";
  await page.route("**/api/v1/auth/tokens", (route) => route.fulfill({ status: 401, json: { detail: "Sign in." } }));
  await page.route("**/api/v1/auth/sessions", (route) => route.fulfill({ status: 201, json: accountSession }));
  await page.route("**/api/v1/notifications**", (route) => route.fulfill({ json: { items: [], unread_count: 0 } }));
  await page.route("**/api/v1/assistant/sessions", (route) => route.fulfill({ json: { items: [], next_cursor: null } }));
  await page.route(`**/api/v1/assistant/sessions/${chatId}`, (route) => route.fulfill({ json: {
    session: { id: chatId, title: "New chat", created_at: date, updated_at: date }, exchanges: [], next_before: null,
  } }));

  await page.goto(assistantUrl);
  await page.getByRole("main").getByRole("link", { name: "Sign in" }).click();
  await page.getByLabel("Email").fill("buyer@example.com");
  await page.getByLabel("Password").fill("test password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(assistantUrl);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible();
});

test("a buyer can retry and resume a saved assistant chat without duplicate messages", async ({ page }) => {
  const date = "2026-12-15T08:00:00Z";
  const sessions = new Map<string, { session: AssistantSession; exchanges: AssistantExchange[] }>();
  const postedIds: string[] = [];
  const firstQuestion = "Find a shirt under 200,000 VND";
  let finishLate: () => void = () => {};
  const lateResponse = new Promise<void>((resolve) => { finishLate = resolve; });

  await page.route("**/api/v1/auth/tokens", (route) => route.fulfill({ json: {
    user: { id: "42", full_name: "Assistant Buyer", role: "buyer", email: "buyer@example.com", google_linked: false },
    access_token: "test", token_type: "Bearer", expires_in: 3600,
  } }));
  await page.route("**/api/v1/notifications**", (route) => route.fulfill({ json: { items: [], unread_count: 0 } }));
  await page.route("**/api/v1/assistant/sessions**", async (route) => {
    const request = route.request();
    const [, , , , , sessionId, resource] = new URL(request.url()).pathname.split("/");
    if (!sessionId) {
      if (request.method() === "GET") {
        return route.fulfill({ json: { items: [...sessions.values()].map((chat) => chat.session), next_cursor: null } });
      }
      const input: { session_id: string } = request.postDataJSON();
      const session = { id: input.session_id, title: "New chat", created_at: date, updated_at: date };
      sessions.set(session.id, { session, exchanges: [] });
      return route.fulfill({ status: 201, json: session });
    }
    const chat = sessions.get(sessionId);
    if (!chat) return route.fulfill({ status: 404, json: { detail: "Chat not found." } });
    if (resource !== "messages") return route.fulfill({ json: { ...chat, next_before: null } });

    const { client_message_id, content }: { client_message_id: string; content: string } = request.postDataJSON();
    postedIds.push(client_message_id);
    let exchange = chat.exchanges.find((item) => item.client_message_id === client_message_id);
    if (!exchange) {
      exchange = {
        id: String(chat.exchanges.length + 1), client_message_id, content, retry_at: null, status: "failed",
        reply: null, created_at: date, updated_at: date,
      };
      chat.exchanges.push(exchange);
      if (chat.exchanges.length === 1) chat.session.title = content;
    }
    if (postedIds.length === 1) {
      return route.fulfill({ status: 503, json: { detail: "The assistant is temporarily unavailable." } });
    }
    if (content === "Make it blue") await lateResponse;
    exchange.status = "completed";
    exchange.reply = {
      message: content === "Make it blue" ? "A blue shirt under 200,000 VND." : "A shirt under 200,000 VND.",
      needs_clarification: false, query: "shirt", max_price_vnd: "200000", interpreter: "llm",
      suggestions: [{
        product: {
          id: "15", name: "Cotton shirt", brand: null, category_slug: "shirts", in_stock: true, primary_image_url: null,
          shop: { name: "Clothing shop", province_code: "HN" }, unit_price_vnd: "190000",
        },
        reasons: ["Price 190,000 VND."],
      }],
    };
    return route.fulfill({ json: exchange });
  });

  await page.goto("/assistant");
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page).toHaveURL(/\/assistant\?session=/);
  const originalChat = page.url();
  await page.getByRole("textbox", { name: "Message" }).fill(firstQuestion);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("alert")).toHaveText("The assistant is temporarily unavailable.");
  await page.getByRole("button", { name: "Retry message" }).click();
  await expect(page.getByRole("link", { name: /Cotton shirt/ })).toHaveAttribute("href", "/products/15");
  expect(postedIds[1]).toBe(postedIds[0]);
  const messages = page.getByRole("list", { name: "Messages" });
  await expect(messages.getByText(firstQuestion, { exact: true })).toHaveCount(1);

  await page.reload();
  await expect(page.getByText(/Open a listing for current price and availability/)).toBeVisible();
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page).not.toHaveURL(originalChat);
  const history = page.getByRole("navigation", { name: "Saved chats" });
  await history.getByRole("link", { name: firstQuestion }).click();
  await expect(page).toHaveURL(originalChat);
  await page.getByRole("textbox", { name: "Message" }).fill("Make it blue");
  await page.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => postedIds.length).toBe(3);
  const late = page.waitForResponse((response) => response.url().endsWith("/messages"));
  await history.getByRole("link", { name: "New chat" }).click();
  finishLate();
  await late;
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible();
  await expect(page.getByText("A blue shirt under 200,000 VND.")).toHaveCount(0);
  await expect(page.getByText("Make it blue", { exact: true })).toHaveCount(0);
});
