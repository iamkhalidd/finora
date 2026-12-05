"use client";

import { useEffect, useMemo, useState } from "react";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { Field } from "@/components/ui/Controls";
import { ErrorState, FormError } from "@/components/ui/States";
import { useAssistantMutations, useAssistantSettings, useAssistantStatus } from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import { ago } from "@/components/assistant/time";

function StatusDot({ ok, label, detail }: { ok: boolean; label: string; detail: string }) {
  return (
    <div className="flex items-center gap-2.5 text-sm">
      <span className={`w-2 h-2 rounded-full shrink-0 ${ok ? "bg-income" : "bg-expense"}`} />
      <span className="font-semibold">{label}</span>
      <span className="text-muted truncate">{detail}</span>
    </div>
  );
}

function timeZones(current: string): string[] {
  const all = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? [];
  return all.includes(current) ? all : [current, ...all];
}

export default function AssistantSettingsPage() {
  const settings = useAssistantSettings();
  const status = useAssistantStatus();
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

  if (settings.isError) return (<><PageHeader title="Assistant settings" back="/assistant" /><div className="px-4"><ErrorState onRetry={() => settings.refetch()} /></div></>);

  const s = status.data;
  return (
    <>
      <PageHeader title="Assistant settings" back="/assistant" />
      <div className="px-4 flex flex-col gap-5 pb-6">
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

        {s && (
          <section className="card p-4 flex flex-col gap-2">
            <h2 className="text-xs font-bold text-muted uppercase">System</h2>
            <StatusDot ok={s.gmail_configured} label="Gmail" detail={s.gmail_configured ? "Ready to connect" : "Not set up on the server"} />
            <StatusDot ok={s.ai_configured} label="AI (DeepSeek)" detail={s.ai_configured ? "Ready" : "API key missing"} />
            <StatusDot ok={s.queue_configured} label="Job queue" detail={s.queue_configured ? "Connected" : "Not set up"} />
            <StatusDot
              ok={s.worker_online}
              label="Background worker"
              detail={s.worker_online ? "Running" : s.worker_last_seen ? `Last seen ${ago(s.worker_last_seen)}` : "Not running"}
            />
            <StatusDot ok={s.encryption_configured} label="Token encryption" detail={s.encryption_configured ? "On" : "Key missing"} />
          </section>
        )}
      </div>
    </>
  );
}
