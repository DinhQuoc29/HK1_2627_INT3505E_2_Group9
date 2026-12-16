import { expect, test } from "@playwright/test";
import type { AssistantExchange, AssistantOutfit, AssistantSession } from "../src/api/assistant";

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

test("an outfit preview stays with its saved option after a shopper swaps a piece", async ({ page }) => {
  const sessionId = "12345678-1234-4234-8234-123456789abc";
  const date = "2026-12-16T08:00:00Z";
  const session = { id: sessionId, title: "Beach outfit", created_at: date, updated_at: date };
  const imageBase64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1ioAAAAASUVORK5CYII=";
  const product = (id: string, name: string, price: string) => ({
    id, name, unit_price_vnd: price, brand: null, category_slug: "clothes", in_stock: true,
    primary_image_url: `data:image/png;base64,${imageBase64}`, shop: { name: "Clothing shop", province_code: "HN" },
  });
  const top = { role: "shirt", product: product("15", "Linen shirt", "360000") };
  const sandals = { role: "sandals", product: product("16", "Tan sandals", "300000") };
  const first: AssistantOutfit = { option: "A", title: "Coastal neutrals", pieces: [top, sandals], subtotal_vnd: "660000", missing: [] };
  const second: AssistantOutfit = {
    option: "B", title: "Casual blue", pieces: [{ role: "shirt", product: product("17", "Blue shirt", "325000") }, sandals],
    subtotal_vnd: "625000", missing: [],
  };
  const swapped: AssistantOutfit = {
    ...first, pieces: [top, { role: "sandals", product: product("18", "Strap sandals", "280000") }], subtotal_vnd: "640000",
  };
  const exchanges: AssistantExchange[] = [];
  let generated = 0;
  let finishPreview: () => void = () => {};
  const generating = new Promise<void>((resolve) => { finishPreview = resolve; });

  await page.route("**/api/v1/auth/tokens", (route) => route.fulfill({ json: {
    user: { id: "42", full_name: "Assistant Buyer", role: "buyer", email: "buyer@example.com", google_linked: false },
    access_token: "test", token_type: "Bearer", expires_in: 3600,
  } }));
  await page.route("**/api/v1/notifications**", (route) => route.fulfill({ json: { items: [], unread_count: 0 } }));
  await page.route("**/api/v1/assistant/sessions", (route) => route.fulfill({ json: { items: [session], next_cursor: null } }));
  await page.route(`**/api/v1/assistant/sessions/${sessionId}`, (route) => route.fulfill({ json: { session, exchanges, next_before: null } }));
  await page.route(`**/api/v1/assistant/sessions/${sessionId}/messages`, (route) => {
    const { client_message_id, content }: { client_message_id: string; content: string } = route.request().postDataJSON();
    const replies = [[], [first, second], [swapped], [swapped]];
    const messages = ["What are you doing at the beach?", "Here are two outfits.", "I swapped the sandals.", "Here is the reviewed outfit."];
    const exchange: AssistantExchange = {
      id: String(exchanges.length + 1), content, client_message_id, retry_at: null, status: "completed", created_at: date, updated_at: date,
      reply: {
        message: messages[exchanges.length], needs_clarification: !exchanges.length, query: null, max_price_vnd: null,
        interpreter: "llm", suggestions: [], outfits: replies[exchanges.length],
      },
    };
    exchanges.push(exchange);
    return route.fulfill({ json: exchange });
  });
  await page.route(`**/api/v1/assistant/sessions/${sessionId}/exchanges/2/outfits/A/preview`, async (route) => {
    if (route.request().method() === "POST") {
      generated += 1;
      await generating;
    } else if (generated === 0) {
      return route.fulfill({ status: 404, json: { detail: "Preview not found." } });
    }
    return route.fulfill({ json: { image_base64: imageBase64, media_type: "image/png" } });
  });

  await page.goto(`/assistant?session=${sessionId}`);
  await page.getByRole("button", { name: /A beach outfit under/ }).click();
  await expect(page.getByText("What are you doing at the beach?")).toBeVisible();
  const input = page.getByRole("textbox", { name: "Message" });
  await input.fill("Walking and dinner");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("region", { name: "Outfit B" })).toBeVisible();
  const outfitA = page.getByRole("region", { name: "Outfit A" });
  await expect(outfitA).toContainText("660,000");
  await outfitA.getByRole("button", { name: "Preview on mannequin" }).click();
  await expect.poll(() => generated).toBe(1);
  await outfitA.getByRole("button", { name: "Swap a piece" }).click();
  await expect(input).toHaveValue("For outfit A, replace ");
  await input.fill("For outfit A, replace the sandals with sandals that have a heel strap.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("link", { name: /Strap sandals/ })).toBeVisible();
  finishPreview();
  await expect(outfitA.first().getByRole("img", { name: "Mannequin wearing outfit A" })).toBeVisible();
  await expect(outfitA.last().getByRole("img", { name: "Mannequin wearing outfit A" })).toHaveCount(0);
  await expect(outfitA.first().getByRole("button", { name: "Swap a piece" })).toHaveCount(0);
  await expect(outfitA.last()).toContainText("640,000");

  await page.reload();
  await outfitA.first().getByRole("button", { name: "Preview on mannequin" }).click();
  await expect(outfitA.first().getByRole("img", { name: "Mannequin wearing outfit A" })).toBeVisible();
  expect(generated).toBe(1);
  await outfitA.last().getByRole("button", { name: "Review outfit" }).click();
  await expect(page.getByText("Here is the reviewed outfit.")).toBeVisible();
  await expect(outfitA.last().getByRole("link", { name: "View cart" })).toHaveAttribute("href", "/cart");
  expect(exchanges.at(-1)?.content).toBe("Review outfit A");
});
