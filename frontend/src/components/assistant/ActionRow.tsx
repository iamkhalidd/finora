"use client";

import { useEffect, useState } from "react";
import Icon from "@/components/ui/Icon";
import { FormError } from "@/components/ui/States";
import { useAssistantMutations } from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { AssistantAction } from "@/lib/types";
import { ago } from "./time";

const STATUS_LABEL: Record<AssistantAction["status"], { label: string; className: string }> = {
  proposed: { label: "Waiting", className: "text-primary" },
  approved: { label: "Working on it", className: "text-muted" },
  rejected: { label: "Declined", className: "text-faint" },
  executed: { label: "Done", className: "text-income" },
  failed: { label: "Failed", className: "text-expense" },
};


type EventPayload = { title?: string; start?: string; end?: string; all_day?: boolean; location?: string | null; notes?: string | null };

/** "Wed 9 Dec, 14:30–15:30" for an event the assistant suggests (times are local). */
function eventWhen(p: EventPayload): string {
  if (!p.start) return "";
  const start = new Date(p.start);
  const day = start.toLocaleDateString("en-NG", { weekday: "short", day: "numeric", month: "short" });
  if (p.all_day) return `${day}, all day`;
  const t = (d: Date) => d.toLocaleTimeString("en-NG", { hour: "2-digit", minute: "2-digit", hour12: false });
  return `${day}, ${t(start)}${p.end ? `–${t(new Date(p.end))}` : ""}`;
}

/** A waiting action. Drafted replies show their text, which can be edited before approving. */
export default function ActionRow({ action }: { action: AssistantAction }) {
  const { approve, reject, editDraft } = useAssistantMutations();
  const isReply = action.kind === "email.send";
  const isEvent = action.kind === "calendar.create";
  const event = action.payload as EventPayload;
  const eventLink = isEvent ? (action.result as { link?: string } | null)?.link : undefined;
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
      {isEvent && (
        <div className="rounded-xl bg-surface-2 px-3 py-2.5 flex flex-col gap-1 text-sm">
          <p className="font-bold">{event.title}</p>
          <p className="flex items-center gap-1.5 text-muted"><Icon name="event" size={16} />{eventWhen(event)}</p>
          {event.location && <p className="flex items-center gap-1.5 text-muted"><Icon name="location_on" size={16} />{event.location}</p>}
          {event.notes && <p className="text-xs text-muted">{event.notes}</p>}
          {eventLink && (
            <a href={eventLink} target="_blank" rel="noreferrer" className="text-xs font-semibold text-primary flex items-center gap-1 mt-0.5">
              Open in Google Calendar <Icon name="open_in_new" size={14} />
            </a>
          )}
        </div>
      )}
      {action.status === "proposed" && isReply && (
        <textarea
          aria-label="Reply text"
          rows={Math.min(10, Math.max(4, body.split("\n").length + 1))}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          className="input resize-y text-base lg:text-sm"
        />
      )}
      {action.status === "proposed" && (
        <div className="flex gap-2">
          <button onClick={() => run(() => reject.mutateAsync(action.id))} disabled={busy} className="btn-ghost flex-1 py-2 text-sm">Decline</button>
          <button onClick={approveIt} disabled={busy} className="btn-primary flex-1 py-2 text-sm">{isReply ? "Send" : isEvent ? "Add to calendar" : "Approve"}</button>
        </div>
      )}
      <FormError message={error} />
    </li>
  );
}

