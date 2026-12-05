"use client";

import { useEffect, useMemo, useState } from "react";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { Field } from "@/components/ui/Controls";
import { ErrorState, FormError } from "@/components/ui/States";
import {
  useAssistantActions, useAssistantMutations, useAssistantSettings, useAssistantStatus, useConnectedAccounts,
} from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { AssistantAction } from "@/lib/types";

/** The API sends UTC times without a zone marker. */
function parseUtc(iso: string) {
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
}

function ago(iso: string) {
  const mins = Math.round((Date.now() - parseUtc(iso).getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} h ago`;
  return parseUtc(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

const STATUS_LABEL: Record<AssistantAction["status"], { label: string; className: string }> = {
  proposed: { label: "Waiting", className: "text-primary" },
  approved: { label: "Approved", className: "text-muted" },
  rejected: { label: "Declined", className: "text-faint" },
  executed: { label: "Done", className: "text-income" },
  failed: { label: "Failed", className: "text-expense" },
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

function StatusDot({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <div className="flex items-center gap-2.5 text-sm">
      <span className={`w-2 h-2 rounded-full shrink-0 ${ok ? "bg-income" : "bg-expense"}`} />
      <span className="font-semibold">{label}</span>
      <span className="text-muted truncate">{detail}</span>
    </div>
  );
}

function ActionRow({ action }: { action: AssistantAction }) {
  const { approve, reject } = useAssistantMutations();
  const [error, setError] = useState("");
  const status = STATUS_LABEL[action.status];
  const run = async (fn: typeof approve) => {
    setError("");
    try {
      await fn.mutateAsync(action.id);
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const busy = approve.isPending || reject.isPending;
  return (
    <li className="px-4 py-3 flex flex-col gap-2">
      <div className="flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold">{action.summary}</p>
          <p className="text-xs text-muted">
            <span className={`font-bold ${status.className}`}>{status.label}</span> · {ago(action.created_at)}
          </p>
          {action.error && <p className="text-xs text-expense mt-1">{action.error}</p>}
        </div>
      </div>
      {action.status === "proposed" && (
        <div className="flex gap-2">
          <button onClick={() => run(reject)} disabled={busy} className="btn-ghost flex-1 py-2 text-sm">Decline</button>
          <button onClick={() => run(approve)} disabled={busy} className="btn-primary flex-1 py-2 text-sm">Approve</button>
        </div>
      )}
      <FormError message={error} />
    </li>
  );
}

function timeZones(current: string): string[] {
  const all = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  return all.includes(current) ? all : [current, ...all];
}

export default function AssistantPage() {
  const settings = useAssistantSettings();
  const status = useAssistantStatus();
  const actions = useAssistantActions();
  const accounts = useConnectedAccounts();
  const { updateSettings } = useAssistantMutations();

  const [timezone, setTimezone] = useState("Africa/Lagos");
  const [briefing, setBriefing] = useState("06:00");
  const [quietStart, setQuietStart] = useState("");
  const [quietEnd, setQuietEnd] = useState("");
  const [senders, setSenders] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const s = settings.data;
    if (!s) return;
    setTimezone(s.timezone);
    setBriefing(s.briefing_time);
    setQuietStart(s.quiet_hours_start ?? "");
    setQuietEnd(s.quiet_hours_end ?? "");
    setSenders(s.excluded_senders.join("\n"));
  }, [settings.data]);

  const zones = useMemo(() => timeZones(timezone), [timezone]);
  const waiting = actions.data?.filter((a) => a.status === "proposed") ?? [];
  const history = actions.data?.filter((a) => a.status !== "proposed") ?? [];

  const toggle = async (enabled: boolean) => {
    setError("");
    try {
      await updateSettings.mutateAsync({ enabled });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    if ((quietStart === "") !== (quietEnd === "")) return setError("Set both ends of quiet hours, or neither.");
    try {
      await updateSettings.mutateAsync({
        timezone,
        briefing_time: briefing,
        quiet_hours_start: quietStart || null,
        quiet_hours_end: quietEnd || null,
        excluded_senders: senders.split(/[\n,]/).map((x) => x.trim()).filter(Boolean),
      });
      setNotice("Saved");
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (settings.isError) return (<><PageHeader title="Assistant" back="/profile" /><div className="px-4"><ErrorState onRetry={() => settings.refetch()} /></div></>);

  return (
    <>
      <PageHeader title="Assistant" back="/profile" />
      <div className="px-4 flex flex-col gap-5 pb-6">
        <section className="card p-4 flex gap-3 items-start">
          <div className="w-10 h-10 rounded-full bg-primary/15 text-primary flex items-center justify-center shrink-0">
            <Icon name="assistant" size={22} />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-bold">Personal assistant</p>
            <p className="text-xs text-muted mt-0.5">
              Reads your email, summarises it, drafts replies and keeps track of follow-ups. Nothing is sent, booked or
              deleted until you approve it here.
            </p>
          </div>
          <Switch
            label="Turn the assistant on"
            checked={settings.data?.enabled ?? false}
            disabled={!settings.data || updateSettings.isPending}
            onChange={toggle}
          />
        </section>

        {waiting.length > 0 && (
          <section className="flex flex-col gap-2">
            <h2 className="text-sm font-bold px-1">Waiting for you</h2>
            <ul className="card divide-y divide-line overflow-hidden">
              {waiting.map((a) => <ActionRow key={a.id} action={a} />)}
            </ul>
          </section>
        )}

        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-bold px-1">Connected accounts</h2>
          <div className="card divide-y divide-line overflow-hidden">
            {accounts.data?.map((acc) => (
              <div key={acc.id} className="px-4 py-3 flex items-center gap-3">
                <Icon name="mail" size={22} className="text-muted" />
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-bold truncate">{acc.account_email}</p>
                  <p className="text-xs text-muted">{acc.last_error ?? (acc.last_sync_at ? `Synced ${ago(acc.last_sync_at)}` : "Not synced yet")}</p>
                </div>
              </div>
            ))}
            <div className="px-4 py-3 flex items-center gap-3">
              <Icon name="add_link" size={22} className="text-faint" />
              <div className="flex-1 min-w-0">
                <p className="text-sm font-bold text-muted">Connect Gmail</p>
                <p className="text-xs text-faint">Coming soon</p>
              </div>
            </div>
          </div>
        </section>

        <form onSubmit={save} className="card p-4 flex flex-col gap-4">
          <h2 className="text-sm font-bold flex items-center gap-2"><Icon name="schedule" size={20} className="text-muted" /> Schedule and privacy</h2>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Morning briefing" htmlFor="briefing">
              <input id="briefing" type="time" required value={briefing} onChange={(e) => setBriefing(e.target.value)} className="input" />
            </Field>
            <Field label="Time zone" htmlFor="tz">
              <select id="tz" value={timezone} onChange={(e) => setTimezone(e.target.value)} className="input">
                {zones.map((z) => <option key={z} value={z}>{z.replace(/_/g, " ")}</option>)}
              </select>
            </Field>
            <Field label="Quiet from" htmlFor="qs">
              <input id="qs" type="time" value={quietStart} onChange={(e) => setQuietStart(e.target.value)} className="input" />
            </Field>
            <Field label="Quiet until" htmlFor="qe">
              <input id="qe" type="time" value={quietEnd} onChange={(e) => setQuietEnd(e.target.value)} className="input" />
            </Field>
          </div>
          <Field label="Never read mail from" htmlFor="senders" hint="One address or domain per line, e.g. doctor@clinic.com or mybank.com">
            <textarea id="senders" rows={3} value={senders} onChange={(e) => setSenders(e.target.value)} className="input resize-y" />
          </Field>
          <FormError message={error} />
          {notice && <p className="text-sm text-income font-semibold flex items-center gap-1.5"><Icon name="check_circle" size={18} filled /> {notice}</p>}
          <button type="submit" disabled={!settings.data || updateSettings.isPending} className="btn-primary">Save</button>
        </form>

        <section className="flex flex-col gap-2">
          <h2 className="text-sm font-bold px-1">Activity</h2>
          {history.length ? (
            <ul className="card divide-y divide-line overflow-hidden">
              {history.map((a) => <ActionRow key={a.id} action={a} />)}
            </ul>
          ) : (
            <p className="card px-4 py-6 text-sm text-muted text-center">Everything the assistant does will be listed here.</p>
          )}
        </section>

        {status.data && (
          <section className="card p-4 flex flex-col gap-2">
            <h2 className="text-xs font-bold text-muted uppercase">System</h2>
            <StatusDot ok={status.data.queue_configured} label="Job queue" detail={status.data.queue_configured ? "Connected" : "Not set up"} />
            <StatusDot
              ok={status.data.worker_online}
              label="Background worker"
              detail={status.data.worker_online ? "Running" : status.data.worker_last_seen ? `Last seen ${ago(status.data.worker_last_seen)}` : "Not running"}
            />
            <StatusDot ok={status.data.encryption_configured} label="Token encryption" detail={status.data.encryption_configured ? "On" : "Key missing"} />
          </section>
        )}
      </div>
    </>
  );
}
