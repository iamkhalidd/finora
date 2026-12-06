"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, FormError } from "@/components/ui/States";
import { useAssistantStatus, useChat, useChatMutations, useChats } from "@/hooks/useAssistant";
import { useVoice } from "@/hooks/useVoice";
import { errorMessage } from "@/lib/format";
import type { Chat, ChatItem } from "@/lib/types";
import ActionRow from "./ActionRow";
import { ago } from "./time";

const SUGGESTIONS = [
  "What needs my reply today?",
  "How much did I spend this month?",
  "Am I over any of my budgets?",
  "Who hasn't answered my emails?",
];

/** The model sometimes marks names with **bold**: show it as bold rather than asterisks. */
function withBold(text: string) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}

/** What to say back after a turn: the answer, and a word about any draft waiting for approval. */
function replyToSpeak(chat: Chat) {
  const lastUser = chat.messages.map((m) => m.role).lastIndexOf("user");
  const turn = chat.messages.slice(lastUser + 1);
  const said = turn.filter((m) => m.role === "assistant").map((m) => m.content).join(" ");
  const drafted = turn.some((m) => m.role === "action");
  return [said, drafted && "There's a draft below. Check it and tap Approve to send it."].filter(Boolean).join(" ");
}

function Bubble({ item, onSpeak }: { item: ChatItem; onSpeak?: (text: string) => void }) {
  if (item.role === "action" && item.action) {
    return (
      <ul className="card divide-y divide-line overflow-hidden">
        <ActionRow action={item.action} />
      </ul>
    );
  }
  const mine = item.role === "user";
  return (
    <div className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <p
        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm whitespace-pre-line break-words ${
          mine ? "bg-primary text-on-primary rounded-br-md" : item.is_error ? "bg-surface text-expense rounded-bl-md" : "bg-surface rounded-bl-md"
        }`}
      >
        {mine ? item.content : withBold(item.content)}
      </p>
      {!mine && onSpeak && !item.is_error && (
        <button onClick={() => onSpeak(item.content)} aria-label="Read aloud" className="self-end ml-1 w-8 h-8 rounded-full flex items-center justify-center text-faint hover:text-ink hover:bg-surface shrink-0">
          <Icon name="volume_up" size={18} />
        </button>
      )}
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

/** A chat with the assistant. With no id it starts a new one on the first message. */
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

  useEffect(() => {
    if (!messages.length && !pending) return;
    // After layout, so the newest message and any draft card are fully in view
    const t = window.setTimeout(() => window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" }), 60);
    return () => window.clearTimeout(t);
  }, [messages.length, pending]);

  /** Sends a message. Returns the chat after the answer, or null if it failed. */
  const submit = async (content: string): Promise<Chat | null> => {
    content = content.trim();
    if (!content || start.isPending || send.isPending) return null;
    setError("");
    setPending(content);
    setText("");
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
    <>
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
      <div className="px-4 flex flex-col gap-3 pb-4 min-h-[calc(100dvh-11rem)] lg:min-h-[calc(100vh-6rem)]">
        {chat.isError && <ErrorState onRetry={() => chat.refetch()} />}

        {activeId === null && !pending && (
          <div className="flex flex-col gap-5 pt-2">
            <div className="card p-4 flex gap-3 items-start">
              <div className="w-10 h-10 rounded-full bg-primary/15 text-primary flex items-center justify-center shrink-0">
                <Icon name="assistant" size={22} />
              </div>
              <p className="text-sm text-muted">
                Ask about your email or your money. I can find emails, summarise them, write replies for you to
                check and send, and look at your spending and budgets. I never send anything without you.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => submit(s)} disabled={busy || !!aiMissing} className="px-3 py-2 rounded-full bg-surface border border-line text-sm hover:border-primary disabled:opacity-50">
                  {s}
                </button>
              ))}
            </div>
            <PastChats />
          </div>
        )}

        {messages.map((m) => <Bubble key={m.id} item={m} onSpeak={voice.supported.speak && !talking ? (t) => void voice.speak(t) : undefined} />)}
        {pending && (
          <>
            <Bubble item={{ id: -1, role: "user", content: pending, is_error: false, action: null, created_at: "" }} />
            <p className="text-sm text-muted flex items-center gap-2 px-1" role="status">
              <Icon name="autorenew" size={18} className="animate-spin" /> Thinking…
            </p>
          </>
        )}

        <div className="mt-auto sticky bottom-[calc(68px+env(safe-area-inset-bottom))] lg:bottom-0 -mx-4 px-4 pt-2 pb-3 lg:pb-4 bg-bg flex flex-col gap-1.5">
          <FormError message={aiMissing ? "The AI isn't set up on the server yet." : error} />
          {talking ? (
            <div className="card p-3 flex items-center gap-3 shadow-lg" role="status" aria-live="polite">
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
            className="card p-2 flex items-end gap-2 shadow-lg"
          >
            <textarea
              aria-label="Message the assistant"
              placeholder="Ask about your email or money…"
              rows={1}
              maxLength={4000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  submit(text);
                }
              }}
              className="flex-1 resize-none bg-transparent px-2 py-2 text-base lg:text-sm outline-none max-h-40"
              style={{ fieldSizing: "content" } as React.CSSProperties}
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
    </>
  );
}
