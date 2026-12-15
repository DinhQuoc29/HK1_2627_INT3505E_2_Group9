import { requestForBuyer } from "./accounts";
import type { Product } from "./catalog";

export type AssistantOutfit = {
  option: "A" | "B";
  title: string;
  pieces: { role: string; product: Product; note?: string | null }[];
  subtotal_vnd: string;
  missing: string[];
};

export type AssistantReply = {
  message: string;
  needs_clarification: boolean;
  query: string | null;
  max_price_vnd: string | null;
  suggestions: { product: Product; reasons: string[] }[];
  interpreter: "llm";
  outfits?: AssistantOutfit[];
};

export type AssistantSession = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type AssistantExchange = {
  id: string;
  client_message_id: string;
  content: string;
  status: "pending" | "completed" | "failed";
  retry_at: string | null;
  reply: AssistantReply | null;
  created_at: string;
  updated_at: string;
};

type SessionPage = { items: AssistantSession[]; next_cursor: string | null };
export type AssistantConversation = {
  session: AssistantSession;
  exchanges: AssistantExchange[];
  next_before: string | null;
};

const sessionsPath = "/assistant/sessions";

export function assistantPath(sessionId: string | null) {
  return sessionId ? `/assistant?${new URLSearchParams({ session: sessionId })}` : "/assistant";
}

export function validAssistantSessionId(value: string | null) {
  return value && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value) ? value : null;
}

export function createAssistantSession(buyerId: string, sessionId: string) {
  return requestForBuyer<AssistantSession>(buyerId, sessionsPath, "POST", { session_id: sessionId });
}

export function fetchAssistantSessions(buyerId: string, cursor: string | null = null) {
  const query = cursor ? `?${new URLSearchParams({ cursor })}` : "";
  return requestForBuyer<SessionPage>(buyerId, `${sessionsPath}${query}`);
}

export function renameAssistantSession(buyerId: string, sessionId: string, title: string) {
  return requestForBuyer<AssistantSession>(buyerId, `${sessionsPath}/${sessionId}`, "PATCH", { title });
}

export function deleteAssistantSession(buyerId: string, sessionId: string) {
  return requestForBuyer<void>(buyerId, `${sessionsPath}/${sessionId}`, "DELETE");
}

export function fetchAssistantConversation(buyerId: string, sessionId: string, before: string | null = null) {
  const query = before ? `?${new URLSearchParams({ before })}` : "";
  return requestForBuyer<AssistantConversation>(buyerId, `${sessionsPath}/${sessionId}${query}`);
}

export function sendAssistantMessage(buyerId: string, sessionId: string, messageId: string, content: string) {
  return requestForBuyer<AssistantExchange>(buyerId, `${sessionsPath}/${sessionId}/messages`, "POST", {
    client_message_id: messageId, content,
  });
}

export function requestOutfitPreview(
  buyerId: string, sessionId: string, exchangeId: string, option: AssistantOutfit["option"], method: "GET" | "POST",
) {
  return requestForBuyer<{ image_base64: string; media_type: string }>(
    buyerId, `${sessionsPath}/${sessionId}/exchanges/${exchangeId}/outfits/${option}/preview`,
    method, undefined, { background: true },
  );
}
