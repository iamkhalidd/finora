"use client";

import { useEffect, useState } from "react";
import { FormError } from "@/components/ui/States";
import { useAssistantMutations } from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { AssistantAction } from "@/lib/types";
import { ago } from "./time";

const STATUS_LABEL: Record<AssistantAction["status"], { label: string; className: string }> = {
  proposed: { label: "Waiting", className: "text-primary" },
  approved: { label: "Sending", className: "text-muted" },
  rejected: { label: "Declined", className: "text-faint" },
  executed: { label: "Done", className: "text-income" },
  failed: { label: "Failed", className: "text-expense" },
};


/** A waiting action. Drafted replies show their text, which can be edited before approving. */
export default function ActionRow({ action }: { action: AssistantAction }) {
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
          className="input resize-y text-base lg:text-sm"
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

