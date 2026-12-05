"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { ErrorState, FormError } from "@/components/ui/States";
import {
  useAssistantActions, useAssistantInbox, useAssistantMutations, useAssistantSettings, useAssistantStatus,
  useBriefing, useConnectedAccounts, useFollowUps,
} from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { AssistantAction, AssistantEmail, ConnectedAccount } from "@/lib/types";
import { ago } from "./time";

const STATUS_LABEL: Record<AssistantAction["status"], { label: string; className: string }> = {
  proposed: { label: "Waiting", className: "text-primary" },
  approved: { label: "Sending", className: "text-muted" },
  rejected: { label: "Declined", className: "text-faint" },
  executed: { label: "Done", className: "text-income" },
  failed: { label: "Failed", className: "text-expense" },
};

const GMAIL_NOTICE: Record<string, { text: string; ok: boolean }> = {
  connected: { text: "Gmail connected. The first sync can take a minute.", ok: true },
  cancelled: { text: "Gmail wasn't connected: you cancelled on Google's screen.", ok: false },
  missing_access: { text: "Gmail wasn't connected: tick the box that lets Finora read your email, then try again.", ok: false },
  error: { text: "Something went wrong connecting Gmail. Try again.", ok: false },
};

function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative w-12 h-7 rounded-full transition shrink-0 disabled:opacity-50 ${checked ? "bg-primary" : "bg-surface-2 border border-line"}`}
    >
      <span className={`absolute top-1 w-5 h-5 rounded-full bg-surface shadow transition-all ${checked ? "left-6" : "left-1"}`} />
    </button>
  );
}

function SectionTitle({ icon, children, right }: { icon: string; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-2 px-1">
      <Icon name={icon} size={18} className="text-muted" />
      <h2 className="text-sm font-bold flex-1">{children}</h2>
      {right}
    </div>
  );
}

/** A waiting action. Drafted replies show their text, which can be edited before approving. */
function ActionRow({ action }: { action: AssistantAction }) {
  const { approve, reject, editDraft } = useAssistantMutations();
  const isReply = action.kind === "email.send";
  const payload = action.payload as { to?: string; body?: string };
  const [body, setBody] = useState(payload.body ?? "");
  const [error, setError] = useState("");
  // Notes written before notes were marked done on creation are still "approved"
  const status = STATUS_LABEL[action.kind === "note" && action.status === "approved" ? "executed" : action.status];
  const busy = approve.isPending || reject.isPending || editDraft.isPending;

  useEffect(() => setBody(payload.body ?? ""), [payload.body]);

  const run = async (fn: () => Promise<unknown>) => {
    setError("");
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const approveIt = () => run(async () => {
    if (isReply && body.trim() !== (payload.body ?? "").trim()) {
      if (!body.trim()) throw new Error("The reply is empty");
      await editDraft.mutateAsync({ id: action.id, body });
    }
    await approve.mutateAsync(action.id);
  });

  return (
    <li className="px-4 py-3 flex flex-col gap-2">
      <div>
        <p className="text-sm font-semibold">{action.summary}</p>
        <p className="text-xs text-muted">
          <span className={`font-bold ${status.className}`}>{status.label}</span> · {ago(action.created_at)}
          {isReply && payload.to && <> · to {payload.to}</>}
        </p>
        {action.error && <p className="text-xs text-expense mt-1">{action.error}</p>}
      </div>
      {action.status === "proposed" && isReply && (
        <textarea
          aria-label="Reply text"
          rows={Math.min(10, Math.max(4, body.split("\n").length + 1))}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          className="input resize-y text-sm"
        />
      )}
      {action.status === "proposed" && (
        <div className="flex gap-2">
          <button onClick={() => run(() => reject.mutateAsync(action.id))} disabled={busy} className="btn-ghost flex-1 py-2 text-sm">Decline</button>
          <button onClick={approveIt} disabled={busy} className="btn-primary flex-1 py-2 text-sm">{isReply ? "Send" : "Approve"}</button>
        </div>
      )}
      <FormError message={error} />
    </li>
  );
}

function EmailRow({ email, aiReady }: { email: AssistantEmail; aiReady: boolean }) {
  const { draft, markDone } = useAssistantMutations();
  const [open, setOpen] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [error, setError] = useState("");
  const busy = draft.isPending || markDone.isPending;
  const run = async (fn: () => Promise<unknown>) => {
    setError("");
    try {
      await fn();
      setOpen(false);
      setInstructions("");
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  return (
    <li className="px-4 py-3 flex flex-col gap-2">
      <div className="flex items-start gap-2">
        <div className="flex-1 min-w-0">
          <p className="text-sm font-bold truncate">
            {email.priority === "high" && <span className="text-expense mr-1" aria-label="Important">●</span>}
            {email.from_name || email.from_addr}
          </p>
          <p className="text-sm truncate">{email.subject || "(no subject)"}</p>
          <p className="text-xs text-muted mt-0.5">{email.summary || email.snippet}</p>
        </div>
        <span className="text-xs text-faint shrink-0">{ago(email.received_at)}</span>
      </div>
      {open && (
        <input
          aria-label="What should the reply say? (optional)"
          placeholder="What should it say? e.g. yes, Thursday works (optional)"
          maxLength={500}
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          className="input text-sm"
        />
      )}
      <div className="flex gap-2">
        <button onClick={() => run(() => markDone.mutateAsync(email.id))} disabled={busy} className="btn-ghost flex-1 py-2 text-sm">Done</button>
        {aiReady && (
          open ? (
            <button onClick={() => run(() => draft.mutateAsync({ id: email.id, instructions }))} disabled={busy} className="btn-primary flex-1 py-2 text-sm">
              {draft.isPending ? "Writing…" : "Write draft"}
            </button>
          ) : (
            <button onClick={() => setOpen(true)} disabled={busy} className="btn-primary flex-1 py-2 text-sm flex items-center justify-center gap-1.5">
              <Icon name="reply" size={18} /> Draft reply
            </button>
          )
        )}
      </div>
      <FormError message={error} />
    </li>
  );
}

function AccountRow({ account }: { account: ConnectedAccount }) {
  const { sync, disconnect, connectGmail } = useAssistantMutations();
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const broken = account.status !== "active";
  const run = async (fn: () => Promise<unknown>) => {
    setError("");
    setNote("");
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const syncIt = () => run(async () => {
    const r = await sync.mutateAsync(account.id);
    setNote(r.queued ? "Syncing in the background" : r.error ? "" : `${r.new} new, ${r.triaged} sorted`);
  });
  const disconnectIt = () => {
    if (!window.confirm(`Disconnect ${account.account_email}? Finora will forget the emails it read from it.`)) return;
    run(() => disconnect.mutateAsync(account.id));
  };
  return (
    <div className="px-4 py-3 flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <Icon name="mail" size={22} className={broken ? "text-expense" : "text-muted"} />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-bold truncate">{account.account_email}</p>
          <p className={`text-xs ${broken ? "text-expense" : "text-muted"}`}>
            {broken
              ? "Finora lost access. Reconnect to keep syncing."
              : account.last_error ?? (account.last_sync_at ? `Synced ${ago(account.last_sync_at)}` : "Not synced yet")}
          </p>
          {note && <p className="text-xs text-income">{note}</p>}
        </div>
        {broken ? (
          <button onClick={() => run(() => connectGmail.mutateAsync())} disabled={connectGmail.isPending} className="btn-primary px-3 py-1.5 text-sm">Reconnect</button>
        ) : (
          <button onClick={syncIt} disabled={sync.isPending} aria-label="Sync now" className="w-9 h-9 rounded-full flex items-center justify-center text-muted hover:text-ink hover:bg-surface-2">
            <Icon name="sync" size={20} className={sync.isPending ? "animate-spin" : ""} />
          </button>
        )}
        <button onClick={disconnectIt} disabled={disconnect.isPending} aria-label="Disconnect" className="w-9 h-9 rounded-full flex items-center justify-center text-muted hover:text-expense hover:bg-surface-2">
          <Icon name="link_off" size={20} />
        </button>
      </div>
      <FormError message={error} />
    </div>
  );
}

export default function AssistantPage() {
  const settings = useAssistantSettings();
  const status = useAssistantStatus();
  const actions = useAssistantActions();
  const accounts = useConnectedAccounts();
  const inbox = useAssistantInbox("needs_reply");
  const followUps = useFollowUps();
  const briefing = useBriefing();
  const { updateSettings, connectGmail, makeBriefing } = useAssistantMutations();

  const [error, setError] = useState("");
  const [briefError, setBriefError] = useState("");
  const [gmailNotice, setGmailNotice] = useState<{ text: string; ok: boolean } | null>(null);

  // Google sends the browser back here with ?gmail=connected (or why it didn't work)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const result = params.get("gmail");
    if (!result) return;
    setGmailNotice(GMAIL_NOTICE[result] ?? GMAIL_NOTICE.error);
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  const waiting = actions.data?.filter((a) => a.status === "proposed") ?? [];
  const history = actions.data?.filter((a) => a.status !== "proposed").slice(0, 15) ?? [];
  const aiReady = status.data?.ai_configured ?? false;
  const gmailReady = status.data?.gmail_configured ?? false;
  const hasAccount = (accounts.data?.length ?? 0) > 0;

  const toggle = async (enabled: boolean) => {
    setError("");
    try {
      await updateSettings.mutateAsync({ enabled });
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const connect = async () => {
    setError("");
    try {
      await connectGmail.mutateAsync();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const briefMe = async () => {
    setBriefError("");
    try {
      await makeBriefing.mutateAsync();
    } catch (err) {
      setBriefError(errorMessage(err));
    }
  };

  if (settings.isError) return (<><PageHeader title="Assistant" /><div className="px-4"><ErrorState onRetry={() => settings.refetch()} /></div></>);

  return (
    <>
      <PageHeader
        title="Assistant"
        right={
          <Link href="/assistant/settings" aria-label="Assistant settings" className="w-10 h-10 rounded-full flex items-center justify-center text-muted hover:text-ink hover:bg-surface">
            <Icon name="settings" size={22} />
          </Link>
        }
      />
      <div className="px-4 flex flex-col gap-5 pb-6">
        {gmailNotice && (
          <p className={`card px-4 py-3 text-sm font-semibold flex items-center gap-2 ${gmailNotice.ok ? "text-income" : "text-expense"}`}>
            <Icon name={gmailNotice.ok ? "check_circle" : "error"} size={18} filled />
            <span className="flex-1">{gmailNotice.text}</span>
            <button onClick={() => setGmailNotice(null)} aria-label="Dismiss" className="text-muted"><Icon name="close" size={18} /></button>
          </p>
        )}

        <section className="card p-4 flex gap-3 items-start">
          <div className="w-10 h-10 rounded-full bg-primary/15 text-primary flex items-center justify-center shrink-0">
            <Icon name="assistant" size={22} />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-bold">Personal assistant</p>
            <p className="text-xs text-muted mt-0.5">
              {settings.data?.enabled
                ? "On. Checks your email every 15 minutes and briefs you each morning. Nothing is sent until you approve it."
                : "Off. Turn it on to check your email every 15 minutes and get a morning briefing. Nothing is sent until you approve it."}
            </p>
          </div>
          <Switch
            label="Turn the assistant on"
            checked={settings.data?.enabled ?? false}
            disabled={!settings.data || updateSettings.isPending}
            onChange={toggle}
          />
        </section>
        <FormError message={error} />

        {hasAccount && (
          <section className="flex flex-col gap-2">
            <SectionTitle
              icon="wb_sunny"
              right={aiReady && (
                <button onClick={briefMe} disabled={makeBriefing.isPending} className="text-sm font-semibold text-primary disabled:opacity-50">
                  {makeBriefing.isPending ? "Writing…" : "Brief me now"}
                </button>
              )}
            >
              Briefing
            </SectionTitle>
            <div className="card px-4 py-3">
              {briefing.data ? (
                <>
                  <p className="text-sm whitespace-pre-line">{briefing.data.content}</p>
                  <p className="text-xs text-faint mt-2">{ago(briefing.data.created_at)}</p>
                </>
              ) : (
                <p className="text-sm text-muted">
                  {aiReady ? "No briefing yet. You'll get one each morning, or ask for one now." : "Briefings need the AI key set on the server."}
                </p>
              )}
              <FormError message={briefError} />
            </div>
          </section>
        )}

        {waiting.length > 0 && (
          <section className="flex flex-col gap-2">
            <SectionTitle icon="task_alt">Waiting for you</SectionTitle>
            <ul className="card divide-y divide-line overflow-hidden">
              {waiting.map((a) => <ActionRow key={a.id} action={a} />)}
            </ul>
          </section>
        )}

        {hasAccount && (
          <section className="flex flex-col gap-2">
            <SectionTitle icon="mark_email_read">Needs a reply</SectionTitle>
            {inbox.data?.length ? (
              <ul className="card divide-y divide-line overflow-hidden">
                {inbox.data.map((e) => <EmailRow key={e.id} email={e} aiReady={aiReady} />)}
              </ul>
            ) : (
              <p className="card px-4 py-6 text-sm text-muted text-center">
                {inbox.isLoading ? "Loading…" : "Nothing needs a reply right now."}
              </p>
            )}
          </section>
        )}

        {(followUps.data?.length ?? 0) > 0 && (
          <section className="flex flex-col gap-2">
            <SectionTitle icon="hourglass_top">Waiting on others</SectionTitle>
            <ul className="card divide-y divide-line overflow-hidden">
              {followUps.data!.map((f) => (
                <li key={f.email_id} className="px-4 py-3">
                  <p className="text-sm font-semibold truncate">{f.subject}</p>
                  <p className="text-xs text-muted">To {f.to} · no answer for {f.days} {f.days === 1 ? "day" : "days"}</p>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="flex flex-col gap-2">
          <SectionTitle icon="mail">Connected accounts</SectionTitle>
          <div className="card divide-y divide-line overflow-hidden">
            {accounts.data?.map((acc) => <AccountRow key={acc.id} account={acc} />)}
            <button
              onClick={connect}
              disabled={!gmailReady || connectGmail.isPending}
              className="w-full px-4 py-3 flex items-center gap-3 text-left hover:bg-surface-2 disabled:hover:bg-transparent"
            >
              <Icon name="add_link" size={22} className={gmailReady ? "text-primary" : "text-faint"} />
              <div className="flex-1 min-w-0">
                <p className={`text-sm font-bold ${gmailReady ? "" : "text-muted"}`}>{hasAccount ? "Connect another Gmail" : "Connect Gmail"}</p>
                <p className="text-xs text-faint">
                  {gmailReady ? "Finora reads your mail and writes drafts. It never sends without you." : "Not set up on the server yet"}
                </p>
              </div>
              <Icon name="chevron_right" size={20} className="text-faint" />
            </button>
          </div>
        </section>

        <section className="flex flex-col gap-2">
          <SectionTitle icon="receipt_long">Activity</SectionTitle>
          {history.length ? (
            <ul className="card divide-y divide-line overflow-hidden">
              {history.map((a) => <ActionRow key={a.id} action={a} />)}
            </ul>
          ) : (
            <p className="card px-4 py-6 text-sm text-muted text-center">Everything the assistant does will be listed here.</p>
          )}
        </section>
      </div>
    </>
  );
}
