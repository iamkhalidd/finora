"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, FormError } from "@/components/ui/States";
import { useAssistantStatus, useChat, useChatMutations, useChats } from "@/hooks/useAssistant";
import { useVisibleViewport } from "@/hooks/useVisibleViewport";
import { useVoice } from "@/hooks/useVoice";
import { errorMessage } from "@/lib/format";
import type { Chat, ChatItem } from "@/lib/types";
import ActionRow from "./ActionRow";
import RichText from "./RichText";
import { ago } from "./time";

const SUGGESTIONS = [
  "What needs my reply today?",
  "How much did I spend this month?",
  "Am I over any of my budgets?",
  "Who hasn't answered my emails?",
];

/** What to say back after a turn: the answer, and a word about any draft waiting for approval. */
function replyToSpeak(chat: Chat) {
  const lastUser = chat.messages.map((m) => m.role).lastIndexOf("user");
  const turn = chat.messages.slice(lastUser + 1);
  const said = turn.filter((m) => m.role === "assistant").map((m) => m.content).join(" ");
  const actions = turn.filter((m) => m.role === "action").map((m) => m.action?.kind);
  const note = actions.includes("email.send")
    ? "There's a draft below. Check it and tap Send to send it."
    : actions.includes("calendar.create")
      ? "There's an event below. Tap Add to calendar to save it."
      : "";
  return [said, note].filter(Boolean).join(" ");
}

function AssistantAvatar() {
  return (
    <span className="w-8 h-8 rounded-full bg-primary/15 text-primary flex items-center justify-center shrink-0" aria-hidden>
      <Icon name="assistant" size={18} />
    </span>
  );
}

function Message({ item, onSpeak }: { item: ChatItem; onSpeak?: (text: string) => void }) {
  if (item.role === "action" && item.action) {
    return (
      <ul className="card divide-y divide-line overflow-hidden ml-11">
        <ActionRow action={item.action} />
      </ul>
    );
  }
  if (item.role === "user") {
    return (
      <div className="flex justify-end pl-10">
        <p className="max-w-full rounded-2xl rounded-br-md bg-primary text-on-primary px-4 py-2.5 text-[15px] leading-relaxed whitespace-pre-wrap break-words">
          {item.content}
        </p>
      </div>
    );
  }
  return (
    <div className="flex gap-3 items-start">
      <AssistantAvatar />
      <div className="flex-1 min-w-0 pt-1">
        {item.is_error ? (
          <p className="text-[15px] leading-relaxed text-expense flex gap-2">
            <Icon name="error" size={20} className="shrink-0 mt-0.5" />
            {item.content}
          </p>
        ) : (
          <div className="text-[15px] leading-relaxed text-ink">
            <RichText text={item.content} />
          </div>
        )}
        {onSpeak && !item.is_error && (
          <button
            onClick={() => onSpeak(item.content)}
            className="mt-1.5 -ml-2 h-8 px-2 rounded-full inline-flex items-center gap-1.5 text-xs font-semibold text-faint hover:text-ink hover:bg-surface"
          >
            <Icon name="volume_up" size={16} /> Listen
          </button>
        )}
      </div>
    </div>
  );
}

function Thinking() {
  return (
    <div className="flex gap-3 items-center" role="status" aria-label="The assistant is thinking">
      <AssistantAvatar />
      <span className="flex gap-1.5 px-1">
        {[0, 150, 300].map((d) => (
          <span key={d} className="w-2 h-2 rounded-full bg-muted animate-bounce" style={{ animationDelay: `${d}ms` }} />
        ))}
      </span>
    </div>
  );
}

function PastChats() {
  const chats = useChats();
  if (!chats.data?.length) return null;
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-bold px-1 flex items-center gap-2"><Icon name="history" size={18} className="text-muted" /> Earlier chats</h2>
      <ul className="card divide-y divide-line overflow-hidden">
        {chats.data.map((c) => (
          <li key={c.id}>
            <Link href={`/assistant/chat/${c.id}`} className="px-4 py-3 flex items-center gap-3 hover:bg-surface-2">
              <span className="flex-1 min-w-0 text-sm font-semibold truncate">{c.title}</span>
              <span className="text-xs text-faint shrink-0">{ago(c.updated_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A chat with the assistant. With no id it starts a new one on the first message.
    It covers the whole screen (header, messages, composer) and follows the visible
    area, so the composer sits right above a phone keyboard. */
export default function ChatView({ chatId }: { chatId: number | null }) {
  const router = useRouter();
  // A new chat gets its id from the first answer; later messages go to it even before the URL changes
  const [createdId, setCreatedId] = useState<number | null>(null);
  const activeId = chatId ?? createdId;
  const chat = useChat(activeId);
  const status = useAssistantStatus();
  const { start, send, remove } = useChatMutations();
  const [text, setText] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState("");
  const busy = start.isPending || send.isPending;
  const voice = useVoice();
  const [talking, setTalking] = useState(false);
  const talkingRef = useRef(false);
  // The voice loop outlives renders, so it reads the current chat from here
  const activeRef = useRef(activeId);
  activeRef.current = activeId;
  const messages = chat.data?.messages ?? [];

  const viewport = useVisibleViewport();
  const scroller = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const nearEnd = useRef(true);

  const scrollToEnd = useCallback((smooth: boolean) => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }, []);

  // New messages, or the "thinking" row: bring the end into view
  useEffect(() => {
    if (!messages.length && !pending) return;
    const t = window.setTimeout(() => scrollToEnd(true), 40);
    return () => window.clearTimeout(t);
  }, [messages.length, pending, scrollToEnd]);

  // The keyboard opening shrinks the screen: stay at the end if the reader was there
  useLayoutEffect(() => {
    if (nearEnd.current) scrollToEnd(false);
  }, [viewport?.height, scrollToEnd]);

  // The page behind the chat must not scroll (iOS scrolls it when the keyboard opens)
  useEffect(() => {
    const root = document.documentElement;
    const before = root.style.overflow;
    root.style.overflow = "hidden";
    return () => {
      root.style.overflow = before;
    };
  }, []);

  // The box grows with what's typed, up to a few lines
  useLayoutEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [text]);

  /** Sends a message. Returns the chat after the answer, or null if it failed. */
  const submit = async (content: string): Promise<Chat | null> => {
    content = content.trim();
    if (!content || start.isPending || send.isPending) return null;
    setError("");
    setPending(content);
    setText("");
    nearEnd.current = true;
    try {
      const id = activeRef.current;
      if (id === null) {
        const created = await start.mutateAsync(content);
        activeRef.current = created.id;
        setCreatedId(created.id);
        router.replace(`/assistant/chat/${created.id}`);
        return created;
      }
      return await send.mutateAsync({ id, content });
    } catch (err) {
      setError(errorMessage(err));
      setText(content);
      return null;
    } finally {
      setPending(null);
    }
  };

  const stopTalking = () => {
    talkingRef.current = false;
    setTalking(false);
    voice.stop();
  };

  /** Hands-free: listen, send, read the answer aloud, listen again, until stopped or quiet. */
  const talk = async () => {
    setError("");
    talkingRef.current = true;
    setTalking(true);
    while (talkingRef.current) {
      const heard = await voice.listen();
      if (!talkingRef.current) break;
      if (!heard.ok) {
        if (heard.reason === "denied") setError("Allow the microphone for this site to talk to the assistant.");
        else if (heard.reason === "error") setError("The microphone stopped. Try again.");
        break; // silence ends the conversation
      }
      const chat = await submit(heard.text);
      if (!talkingRef.current || !chat) break;
      await voice.speak(replyToSpeak(chat));
    }
    talkingRef.current = false;
    setTalking(false);
  };

  useEffect(() => () => { talkingRef.current = false; }, []);

  const deleteChat = async () => {
    if (chatId === null || !window.confirm("Delete this chat?")) return;
    try {
      await remove.mutateAsync(chatId);
      router.replace("/assistant/chat");
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const aiMissing = status.data && !status.data.ai_configured;

  return (
    <div
      className="fixed inset-x-0 top-0 lg:left-64 z-40 flex flex-col bg-bg"
      style={{
        height: viewport ? `${viewport.height}px` : "100dvh",
        transform: viewport?.top ? `translateY(${viewport.top}px)` : undefined,
      }}
    >
      <div className="shrink-0 border-b border-line">
        <div className="max-w-2xl mx-auto">
          <PageHeader
            title={chatId === null ? "Ask the assistant" : chat.data?.title ?? "Chat"}
            back="/assistant"
            right={
              chatId !== null && (
                <>
                  <Link href="/assistant/chat" aria-label="New chat" className="w-10 h-10 rounded-full flex items-center justify-center text-muted hover:text-ink hover:bg-surface">
                    <Icon name="add_comment" size={22} />
                  </Link>
                  <button onClick={deleteChat} aria-label="Delete chat" className="w-10 h-10 rounded-full flex items-center justify-center text-muted hover:text-expense hover:bg-surface">
                    <Icon name="delete" size={22} />
                  </button>
                </>
              )
            }
          />
        </div>
      </div>

      <div
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget;
          nearEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
        className="flex-1 min-h-0 overflow-y-auto overscroll-contain"
      >
        <div className="max-w-2xl mx-auto px-4 py-5 flex flex-col gap-6">
          {chat.isError && <ErrorState onRetry={() => chat.refetch()} />}

          {activeId === null && !pending && (
            <div className="flex flex-col gap-6">
              <div className="flex flex-col items-center text-center gap-3 pt-4">
                <span className="w-14 h-14 rounded-full bg-primary/15 text-primary flex items-center justify-center">
                  <Icon name="assistant" size={30} />
                </span>
                <h2 className="text-lg font-extrabold">How can I help?</h2>
                <p className="text-sm text-muted max-w-sm">
                  Ask about your email or your money. I can find and summarise emails, write replies for you to
                  check, and look at your spending and budgets. I never send anything without you.
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => submit(s)} disabled={busy || !!aiMissing} className="card px-4 py-3 text-left text-sm font-semibold hover:border-primary disabled:opacity-50">
                    {s}
                  </button>
                ))}
              </div>
              <PastChats />
            </div>
          )}

          {messages.map((m) => (
            <Message key={m.id} item={m} onSpeak={voice.supported.speak && !talking ? (t) => void voice.speak(t) : undefined} />
          ))}
          {pending && (
            <>
              <Message item={{ id: -1, role: "user", content: pending, is_error: false, action: null, created_at: "" }} />
              <Thinking />
            </>
          )}
        </div>
      </div>

      <div className="shrink-0 border-t border-line bg-bg">
        <div className="max-w-2xl mx-auto px-4 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))] flex flex-col gap-1.5">
          <FormError message={aiMissing ? "The AI isn't set up on the server yet." : error} />
          {talking ? (
            <div className="card p-3 flex items-center gap-3" role="status" aria-live="polite">
              <span className={`w-10 h-10 rounded-full flex items-center justify-center shrink-0 ${voice.state === "listening" ? "bg-expense/15 text-expense animate-pulse" : "bg-primary/15 text-primary"}`}>
                <Icon name={voice.state === "speaking" ? "volume_up" : busy ? "autorenew" : "mic"} size={22} className={busy && voice.state !== "speaking" ? "animate-spin" : ""} />
              </span>
              <p className="flex-1 min-w-0 text-sm">
                <span className="font-semibold">{voice.state === "listening" ? "Listening…" : voice.state === "speaking" ? "Speaking…" : "Thinking…"}</span>
                {voice.state === "listening" && voice.interim && <span className="block text-muted truncate">{voice.interim}</span>}
                {voice.state === "listening" && !voice.interim && <span className="block text-muted">Go ahead. Stop talking to send.</span>}
              </p>
              <button onClick={stopTalking} className="btn-ghost h-10 px-4 text-sm shrink-0">
                <Icon name="stop" size={18} /> Stop
              </button>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submit(text);
              }}
              className="card p-1.5 pl-3 flex items-end gap-1.5 focus-within:border-primary transition-colors"
            >
              <textarea
                ref={input}
                aria-label="Message the assistant"
                placeholder="Ask about email or money…"
                rows={1}
                maxLength={4000}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  // With a keyboard, Enter sends; on phones Enter is a new line and the button sends
                  if (e.key === "Enter" && !e.shiftKey && !window.matchMedia("(pointer: coarse)").matches) {
                    e.preventDefault();
                    submit(text);
                  }
                }}
                className="flex-1 min-w-0 resize-none bg-transparent py-2 text-base lg:text-[15px] leading-6 outline-none"
              />
              {voice.supported.listen && !text.trim() && (
                <button type="button" onClick={talk} disabled={busy || !!aiMissing} aria-label="Talk to the assistant" title="Talk to the assistant" className="w-10 h-10 rounded-full flex items-center justify-center shrink-0 text-muted hover:text-ink hover:bg-surface-2 disabled:opacity-50">
                  <Icon name="mic" size={22} />
                </button>
              )}
              <button type="submit" disabled={busy || !text.trim() || !!aiMissing} aria-label="Send" className="btn-primary w-10 h-10 p-0 rounded-full flex items-center justify-center shrink-0">
                <Icon name="send" size={20} />
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
