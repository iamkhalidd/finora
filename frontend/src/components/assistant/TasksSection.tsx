"use client";

import { useState } from "react";
import Icon from "@/components/ui/Icon";
import { FormError } from "@/components/ui/States";
import { useAssistantMutations, useTasks } from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { Task } from "@/lib/types";

// Dates come as YYYY-MM-DD; read them at midday so no time zone moves them a day
const day = (d: string) => new Date(`${d}T12:00:00`);

function dueLabel(d: string): string {
  const gap = Math.round((day(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (gap === 0) return "Today";
  if (gap === 1) return "Tomorrow";
  if (gap === -1) return "Yesterday";
  return day(d).toLocaleDateString("en-NG", { weekday: "short", day: "numeric", month: "short" });
}

/** Ask once for browser notifications, from a click, so reminders can pop up. */
export function askToNotify() {
  if (typeof Notification !== "undefined" && Notification.permission === "default") {
    Notification.requestPermission().catch(() => undefined);
  }
}

function TaskRow({ task }: { task: Task }) {
  const { updateTask } = useAssistantMutations();
  const done = task.status === "done";
  const remindToday = task.remind_at && task.remind_at.slice(0, 10) !== task.due_on ? dueLabel(task.remind_at.slice(0, 10)) : null;
  const meta = [
    task.due_on && { text: task.overdue ? `Was due ${dueLabel(task.due_on)}` : dueLabel(task.due_on), late: task.overdue },
    task.remind_at && { text: `${remindToday ? `${remindToday} ` : ""}${task.remind_at.slice(11, 16)}`, icon: "alarm" },
  ].filter(Boolean) as { text: string; late?: boolean; icon?: string }[];
  return (
    <li className={`px-3 py-2.5 flex items-start gap-2 ${done ? "opacity-60" : ""}`}>
      <button
        onClick={() => updateTask.mutate({ id: task.id, status: done ? "open" : "done" })}
        disabled={updateTask.isPending}
        aria-label={done ? `Mark "${task.title}" as not done` : `Mark "${task.title}" as done`}
        className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 hover:bg-surface-2 ${done ? "text-income" : "text-faint"}`}
      >
        <Icon name={done ? "check_circle" : "radio_button_unchecked"} size={22} filled={done} />
      </button>
      <div className="flex-1 min-w-0 pt-1">
        <p className={`text-sm font-semibold ${done ? "line-through" : ""}`}>{task.title}</p>
        {(meta.length > 0 || task.email_subject) && (
          <p className="text-xs text-muted flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-0.5">
            {meta.map((m) => (
              <span key={m.text} className={`inline-flex items-center gap-0.5 ${m.late ? "text-expense font-semibold" : ""}`}>
                {m.icon && <Icon name={m.icon} size={14} />}
                {m.text}
              </span>
            ))}
            {task.email_subject && (
              <span className="truncate max-w-full">From {task.email_from ? `${task.email_from}: ` : ""}{task.email_subject}</span>
            )}
          </p>
        )}
      </div>
      {!done && (
        <button
          onClick={() => updateTask.mutate({ id: task.id, status: "dismissed" })}
          disabled={updateTask.isPending}
          aria-label={`Remove "${task.title}"`}
          title="Remove"
          className="w-8 h-8 rounded-full flex items-center justify-center text-faint hover:text-ink hover:bg-surface-2 shrink-0"
        >
          <Icon name="close" size={18} />
        </button>
      )}
    </li>
  );
}

export default function TasksSection() {
  const list = useTasks();
  const { addTask } = useAssistantMutations();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [time, setTime] = useState("");
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    setError("");
    if (time) askToNotify();
    try {
      await addTask.mutateAsync({ title: title.trim(), due_on: due || null, remind_time: time || null });
      setTitle("");
      setDue("");
      setTime("");
      setMore(false);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const tasks = list.data ?? [];
  const open = tasks.filter((t) => t.status === "open").length;

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center gap-2 px-1">
        <Icon name="checklist" size={18} className="text-muted" />
        <h2 className="text-sm font-bold flex-1">To do</h2>
        {open > 0 && <span className="text-xs text-muted">{open} open</span>}
      </div>
      <div className="card overflow-hidden">
        <form onSubmit={add} className="px-3 py-2.5 flex flex-col gap-2 border-b border-line">
          <div className="flex gap-2">
            <input
              aria-label="New task"
              placeholder="Add a task or reminder"
              maxLength={200}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              onFocus={() => setMore(true)}
              className="input text-sm flex-1 min-w-0"
            />
            <button type="submit" disabled={!title.trim() || addTask.isPending} className="btn-primary px-4 text-sm">
              Add
            </button>
          </div>
          {more && (
            <div className="flex gap-2">
              <label className="flex-1 min-w-0 text-xs text-muted flex flex-col gap-1">
                Due
                <input type="date" value={due} onChange={(e) => setDue(e.target.value)} className="input text-sm" />
              </label>
              <label className="flex-1 min-w-0 text-xs text-muted flex flex-col gap-1">
                Remind me at
                <input type="time" value={time} onChange={(e) => setTime(e.target.value)} className="input text-sm" />
              </label>
            </div>
          )}
          <FormError message={error} />
        </form>
        {tasks.length ? (
          <ul className="divide-y divide-line">
            {tasks.map((t) => <TaskRow key={t.id} task={t} />)}
          </ul>
        ) : (
          <p className="px-4 py-5 text-sm text-muted text-center">
            {list.isLoading ? "Loading…" : "Nothing to do. Tasks from your email and the chat show up here too."}
          </p>
        )}
      </div>
    </section>
  );
}
