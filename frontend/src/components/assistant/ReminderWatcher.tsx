"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import Icon from "@/components/ui/Icon";
import { useAssistantMutations } from "@/hooks/useAssistant";
import { api } from "@/lib/api";
import { showLocal } from "@/lib/push";
import type { Task } from "@/lib/types";

const EVERY = 60_000;

/**
 * While Finora is open, asks once a minute for reminders that are due. Each one comes back
 * once: it pops up here (and as a browser notification when allowed) until it's dismissed.
 */
export default function ReminderWatcher() {
  const queryClient = useQueryClient();
  const { updateTask } = useAssistantMutations();
  const [due, setDue] = useState<Task[]>([]);

  useEffect(() => {
    let stopped = false;
    const check = async () => {
      if (document.visibilityState === "hidden" && typeof Notification !== "undefined" && Notification.permission !== "granted") return;
      try {
        const found = (await api.post<Task[]>("/assistant/tasks/reminders")).data;
        if (stopped || !found.length) return;
        setDue((now) => [...now, ...found.filter((t) => !now.some((n) => n.id === t.id))]);
        queryClient.invalidateQueries({ queryKey: ["assistant", "tasks"] });
        // In a background tab the pop-up isn't seen: show a system notification too
        if (document.visibilityState === "hidden") found.forEach((t) => showLocal(t.title, "Reminder", `task-${t.id}`));
      } catch {
        // offline, signed out or the assistant isn't set up: try again next minute
      }
    };
    check();
    const timer = window.setInterval(check, EVERY);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [queryClient]);

  if (!due.length) return null;
  const close = (id: number) => setDue((now) => now.filter((t) => t.id !== id));

  return (
    <div className="fixed top-3 inset-x-3 lg:left-auto lg:right-4 lg:w-96 z-50 flex flex-col gap-2" role="status" aria-live="polite">
      {due.map((t) => (
        <div key={t.id} className="card shadow-lg px-4 py-3 flex items-start gap-3">
          <Icon name="alarm" size={22} className="text-primary shrink-0 mt-0.5" />
          <div className="flex-1 min-w-0">
            <p className="text-xs font-bold text-muted">Reminder</p>
            <p className="text-sm font-semibold">{t.title}</p>
            <div className="flex gap-2 mt-2">
              <button
                onClick={() => { updateTask.mutate({ id: t.id, status: "done" }); close(t.id); }}
                className="btn-primary py-1.5 px-3 text-sm"
              >
                Done
              </button>
              <button onClick={() => close(t.id)} className="btn-ghost py-1.5 px-3 text-sm">Close</button>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
