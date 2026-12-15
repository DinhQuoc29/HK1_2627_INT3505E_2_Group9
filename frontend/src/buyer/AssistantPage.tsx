import { useEffect, useRef, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import {
  assistantPath, createAssistantSession, deleteAssistantSession, fetchAssistantConversation, fetchAssistantSessions, renameAssistantSession, sendAssistantMessage,
  type AssistantConversation, type AssistantExchange, type AssistantOutfit, type AssistantSession,
} from "../api/assistant";
import { Icon } from "../icons";
import { navigate } from "../navigation";
import { AssistantOutfitCard } from "./AssistantOutfitCard";
import type { AccountState } from "./BuyerAccount";
import { ProductCard } from "./ProductCard";

type SignedIn = Extract<AccountState, { status: "signed_in" }>;

const EXAMPLES = [
  "Find me a shirt under 200,000 VND", "A beach outfit under 1,000,000 VND", "A gift for someone who loves cooking",
];

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The assistant is temporarily unavailable. Try again.";
}

export function AssistantPage({ account, sessionId }: { account: AccountState; sessionId: string | null }) {
  useEffect(() => {
    function revalidateRestoredPage(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", revalidateRestoredPage);
    return () => window.removeEventListener("pageshow", revalidateRestoredPage);
  }, []);

  return (
    <section className="assistant">
      <header className="assistant-hero">
        <span className="assistant-avatar" aria-hidden="true"><Icon name="sparkle" size={26} /></span>
        <div>
          <h1>Shopping assistant</h1>
          <p>Find a product, compare listings, or build an outfit within your budget.</p>
        </div>
      </header>
      {account.status === "loading" && <p role="status">Loading your account…</p>}
      {account.status === "error" && <p role="alert">Could not load your account. Reload the page to try again.</p>}
      {account.status === "guest" && (
        <p><a href={`/sign-in?${new URLSearchParams({ next: assistantPath(sessionId) })}`}>Sign in</a> to start or resume a saved chat.</p>
      )}
      {account.status === "signed_in" && (account.buyer.role === "buyer" ? (
        <SavedChats key={`${account.buyer.id}:${sessionId}`} account={account} sessionId={sessionId} />
      ) : <p>Sign in with a buyer account to use the shopping assistant.</p>)}
    </section>
  );
}

function SavedChats({ account, sessionId }: { account: SignedIn; sessionId: string | null }) {
  const buyerId = account.buyer.id;
  const [items, setItems] = useState<AssistantSession[]>();
  const [cursor, setCursor] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string>();
  const [createError, setCreateError] = useState<string>();
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [creating, setCreating] = useState(false);
  const createId = useRef<string>(undefined);
  const active = useRef(false);

  useEffect(() => {
    active.current = true;
    void fetchAssistantSessions(buyerId).then(
      (page) => {
        if (!active.current) return;
        setItems(page.items);
        setCursor(page.next_cursor);
      },
      (failure: unknown) => { if (active.current) setHistoryError(errorMessage(failure)); },
    );
    return () => { active.current = false; };
  }, [buyerId]);

  async function newChat() {
    if (creating) return;
    createId.current ??= window.crypto.randomUUID();
    setCreating(true);
    setCreateError(undefined);
    try {
      const created = await createAssistantSession(buyerId, createId.current);
      if (active.current) navigate(assistantPath(created.id));
    } catch (failure) {
      if (active.current) setCreateError(errorMessage(failure));
    } finally {
      if (active.current) setCreating(false);
    }
  }

  async function loadHistory() {
    setLoadingHistory(true);
    setHistoryError(undefined);
    try {
      const page = await fetchAssistantSessions(buyerId, cursor);
      if (!active.current) return;
      setItems((current) => [...new Map([...(current ?? []), ...page.items].map((item) => [item.id, item])).values()]);
      setCursor(page.next_cursor);
    } catch (failure) {
      if (active.current) setHistoryError(errorMessage(failure));
    } finally {
      if (active.current) setLoadingHistory(false);
    }
  }

  return (
    <div className="assistant-layout">
      <nav className="assistant-history" aria-label="Saved chats">
        <button className="account-secondary" type="button" disabled={creating} onClick={() => void newChat()}>
          {creating ? "Starting chat…" : "New chat"}
        </button>
        {createError && <p role="alert">{createError}</p>}
        {!items && !historyError && <p role="status">Loading saved chats…</p>}
        {items?.length === 0 && <p className="muted">No saved chats yet.</p>}
        {Boolean(items?.length) && <ul>
          {items?.map((item) => <ChatItem key={item.id} item={item} current={item.id === sessionId} buyerId={buyerId}
            onRenamed={(title) => setItems((current) => current?.map((chat) => chat.id === item.id ? { ...chat, title } : chat))}
            onDeleted={() => {
              setItems((current) => current?.filter((chat) => chat.id !== item.id));
              if (item.id === sessionId) navigate(assistantPath(null));
            }} />)}
        </ul>}
        {historyError && <p role="alert">{historyError}</p>}
        {(cursor || historyError) && (
          <button className="account-secondary" type="button" disabled={loadingHistory} onClick={() => void loadHistory()}>
            {historyError ? "Retry chat history" : "Older chats"}
          </button>
        )}
      </nav>
      {sessionId ? (
        <Conversation account={account} sessionId={sessionId} onTitleChange={(title) => {
          setItems((current) => current?.map((item) => item.id === sessionId ? { ...item, title } : item));
        }} />
      ) : <p>Start a new chat or select a saved conversation.</p>}
    </div>
  );
}

function ChatItem({ item, current, buyerId, onRenamed, onDeleted }: {
  item: AssistantSession; current: boolean; buyerId: string;
  onRenamed: (title: string) => void; onDeleted: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(item.title);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try { await action(); } catch (failure) { setError(errorMessage(failure)); } finally { setBusy(false); }
  }

  if (editing) {
    return <li>
      <form className="assistant-rename" onSubmit={(event) => {
        event.preventDefault();
        void run(async () => {
          const saved = await renameAssistantSession(buyerId, item.id, title);
          onRenamed(saved.title);
          setEditing(false);
        });
      }}>
        <input value={title} maxLength={60} required aria-label="Chat name" autoFocus
               onChange={(event) => setTitle(event.target.value)} />
        <button className="account-secondary" type="submit" disabled={busy || !title.trim()}>Save</button>
        <button className="account-secondary" type="button" disabled={busy}
                onClick={() => { setEditing(false); setTitle(item.title); setError(undefined); }}>Cancel</button>
      </form>
      {error && <p role="alert">{error}</p>}
    </li>;
  }
  return <li>
    <a href={assistantPath(item.id)} aria-current={current ? "page" : undefined}>{item.title}</a>
    <span className="assistant-chat-actions">
      <button className="account-secondary" type="button" disabled={busy} aria-label={`Rename ${item.title}`}
              onClick={() => { setTitle(item.title); setEditing(true); }}>Rename</button>
      <button className="account-secondary" type="button" disabled={busy} aria-label={`Delete ${item.title}`}
              onClick={() => {
                if (!window.confirm(`Delete "${item.title}"? This cannot be undone.`)) return;
                void run(async () => { await deleteAssistantSession(buyerId, item.id); onDeleted(); });
              }}>Delete</button>
    </span>
    {error && <p role="alert">{error}</p>}
  </li>;
}

function Conversation({ account, sessionId, onTitleChange }: {
  account: SignedIn; sessionId: string; onTitleChange: (title: string) => void;
}) {
  const buyerId = account.buyer.id;
  const [conversation, setConversation] = useState<AssistantConversation>();
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string>();
  const [sendError, setSendError] = useState<string>();
  const [newReplies, setNewReplies] = useState<string[]>([]);
  const [retryReady, setRetryReady] = useState(false);
  const active = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const latest = conversation?.exchanges.at(-1);
  const outfitExchange = conversation?.exchanges.filter((exchange) => exchange.reply?.outfits?.length).at(-1);
  const retryAt = latest?.retry_at;
  const unresolved = latest && latest.status !== "completed";

  useEffect(() => {
    active.current = true;
    void fetchAssistantConversation(buyerId, sessionId).then(
      (result) => { if (active.current) setConversation(result); },
      (failure: unknown) => { if (active.current) setLoadError(errorMessage(failure)); },
    );
    return () => { active.current = false; };
  }, [buyerId, sessionId]);

  useEffect(() => {
    const delay = retryAt ? Date.parse(retryAt) - Date.now() : 0;
    setRetryReady(delay <= 0);
    if (delay > 0) {
      const timer = window.setTimeout(() => setRetryReady(true), delay);
      return () => window.clearTimeout(timer);
    }
  }, [retryAt]);

  function mergeExchange(exchange: AssistantExchange) {
    setConversation((current) => {
      if (!current) return current;
      const items = new Map(current.exchanges.map((item) => [item.client_message_id, item]));
      items.set(exchange.client_message_id, exchange);
      return { ...current, exchanges: [...items.values()] };
    });
  }

  async function checkConversation(older = false, failedMessageId?: string) {
    setLoading(true);
    setLoadError(undefined);
    try {
      const result = await fetchAssistantConversation(buyerId, sessionId, older ? conversation?.next_before : null);
      if (!active.current) return;
      const recovered = result.exchanges.find((item) => item.client_message_id === failedMessageId);
      if (recovered?.status === "completed") {
        setSendError(undefined);
        setNewReplies((current) => [...current, recovered.client_message_id]);
      }
      onTitleChange(result.session.title);
      setConversation((current) => {
        if (!current) return result;
        const exchanges = older ? [...result.exchanges, ...current.exchanges] : [...current.exchanges, ...result.exchanges];
        return {
          ...result, exchanges: [...new Map(exchanges.map((item) => [item.client_message_id, item])).values()],
          next_before: older ? result.next_before : current.next_before,
        };
      });
    } catch (failure) {
      if (active.current) setLoadError(errorMessage(failure));
    } finally {
      if (active.current) setLoading(false);
    }
  }

  async function send(text: string, messageId?: string) {
    const content = text.trim();
    if (!content || pending || (!messageId && unresolved)) return;
    const id = messageId ?? window.crypto.randomUUID();
    const now = new Date().toISOString();
    const sending: AssistantExchange = latest?.client_message_id === id
      ? { ...latest, status: "pending" }
      : { id, client_message_id: id, content, status: "pending", reply: null, retry_at: null, created_at: now, updated_at: now };
    mergeExchange(sending);
    setDraft("");
    setPending(true);
    setSendError(undefined);
    try {
      const response = await sendAssistantMessage(buyerId, sessionId, id, content);
      if (!active.current) return;
      if (conversation?.exchanges.length === 0) onTitleChange(Array.from(content).slice(0, 60).join("").trimEnd());
      setNewReplies((current) => [...current, id]);
      mergeExchange(response);
    } catch (failure) {
      if (!active.current) return;
      setSendError(errorMessage(failure));
      if (!messageId && failure instanceof AccountRequestError && failure.status === 409) {
        setDraft(content);
        setConversation((current) => current && {
          ...current, exchanges: current.exchanges.filter((item) => item.client_message_id !== id),
        });
      } else {
        mergeExchange({ ...sending, status: "failed", retry_at: null });
      }
      await checkConversation(false, id);
    } finally {
      if (active.current) setPending(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(draft);
  }

  function startSwap(option: AssistantOutfit["option"]) {
    setDraft(`For outfit ${option}, replace `);
    input.current?.focus();
  }

  return (
    <div className="assistant-conversation">
      <p className="muted">Your chat is saved. Relevant chat text is sent to an external AI model.</p>
      {loadError && <div className="notice" role="alert">
        <p>{loadError}</p>
        <button className="account-secondary" type="button" disabled={loading} onClick={() => void checkConversation()}>
          Reload chat
        </button>
      </div>}
      {!conversation && !loadError && <p role="status">Loading chat…</p>}
      {conversation && <>
        {conversation.next_before && <button className="account-secondary" type="button" disabled={loading || pending}
          onClick={() => void checkConversation(true)}>Older messages</button>}
        {conversation.exchanges.length === 0 && (
          <div className="prompt-chips">
            {EXAMPLES.map((example) => <button key={example} type="button" onClick={() => void send(example)}>
              <Icon name="chat" size={14} /> {example}
            </button>)}
          </div>
        )}
        <ol className="chat-log" aria-label="Messages" aria-live="polite">
          {conversation.exchanges.map((exchange) => (
            <ChatMessage key={exchange.client_message_id} exchange={exchange} account={account}
              sessionId={sessionId} historical={!newReplies.includes(exchange.client_message_id)}
              outfitActions={exchange.id === outfitExchange?.id && !pending && !unresolved ? {
                review: (option) => void send(`Review outfit ${option}`), swap: startSwap,
              } : undefined} />
          ))}
        </ol>
        {pending && <p className="typing" role="status"><span /><span /><span /> Waiting for the assistant…</p>}
        {sendError && <p className="notice" role="alert">{sendError}</p>}
        {unresolved && !pending && (
          <div className="assistant-actions">
            {latest.status === "pending" && <p className="muted">This message is still processing.</p>}
            {latest.status === "failed" && !sendError && <p className="muted">This message needs to be retried.</p>}
            <button className="account-secondary" type="button" disabled={!retryReady || loading}
              onClick={() => void send(latest.content, latest.client_message_id)}>Retry message</button>
            {latest.status === "pending" && (
              <button className="account-secondary" type="button" disabled={loading}
                onClick={() => void checkConversation()}>Check for reply</button>
            )}
          </div>
        )}
        <form className="search-bar assistant-form" onSubmit={submit}>
          <input ref={input} aria-label="Message" value={draft} maxLength={1000} placeholder="e.g. a beach outfit under 1,000,000 VND"
            onChange={(event) => setDraft(event.currentTarget.value)} />
          <button type="submit" disabled={pending || Boolean(unresolved) || !draft.trim()}>
            <Icon name="send" /><span>Send</span>
          </button>
        </form>
      </>}
    </div>
  );
}

function ChatMessage({ exchange, account, sessionId, historical, outfitActions }: {
  exchange: AssistantExchange; account: SignedIn; sessionId: string; historical: boolean;
  outfitActions?: { review: (option: AssistantOutfit["option"]) => void; swap: (option: AssistantOutfit["option"]) => void };
}) {
  const { content, reply, updated_at } = exchange;
  return (
    <li>
      <p className="chat-user">{content}</p>
      {reply && (
        <div className="chat-assistant">
          <span className="chat-avatar" aria-hidden="true"><Icon name="sparkle" size={16} /></span>
          <div className="chat-body">
            <p>{reply.message}</p>
            {reply.suggestions.length > 0 && <>
              {historical && <p className="muted">
                Suggested <time dateTime={updated_at}>{new Date(updated_at).toLocaleString()}</time>.
                Open a listing for current price and availability.
              </p>}
              <ul className="product-grid">
                {reply.suggestions.map(({ product, reasons }) => (
                  <li key={product.id} className="assistant-suggestion">
                    <ProductCard product={product} account={account} showCartAction={!historical} />
                    <ul className="reason-list">{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
                  </li>
                ))}
              </ul>
            </>}
            {Boolean(reply.outfits?.length) && <div className="assistant-outfits">
              {historical && <p className="muted">Saved outfit prices and availability may have changed.</p>}
              {reply.outfits?.map((outfit) => (
                <AssistantOutfitCard key={outfit.option} outfit={outfit} account={account} sessionId={sessionId}
                  exchangeId={exchange.id} showCartActions={!historical && Boolean(outfitActions)}
                  onReview={outfitActions && (() => outfitActions.review(outfit.option))}
                  onSwap={outfitActions && (() => outfitActions.swap(outfit.option))} />
              ))}
            </div>}
          </div>
        </div>
      )}
    </li>
  );
}
