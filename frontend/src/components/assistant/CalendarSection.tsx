"use client";

import { useState } from "react";
import Icon from "@/components/ui/Icon";
import { FormError } from "@/components/ui/States";
import { useAssistantMutations, useCalendarDays } from "@/hooks/useAssistant";
import { errorMessage } from "@/lib/format";
import type { CalendarEvent } from "@/lib/types";

const time = (iso: string) => iso.slice(11, 16); // local "HH:MM", sent without a zone

function dayLabel(date: string, index: number): string {
  if (index === 0) return "Today";
  if (index === 1) return "Tomorrow";
  return new Date(`${date}T12:00:00`).toLocaleDateString("en-NG", { weekday: "long", day: "numeric", month: "short" });
}

function EventRow({ event, date }: { event: CalendarEvent; date: string }) {
  // Timed events that started on an earlier day show from midnight
  const startsToday = event.start.slice(0, 10) === date;
  const now = new Date();
  const ended = !event.all_day && event.end != null && new Date(event.end) < now;
  return (
    <li className={`px-4 py-3 flex gap-3 ${ended ? "opacity-50" : ""}`}>
      <div className="w-14 shrink-0 text-xs font-bold tabular-nums pt-0.5">
        {event.all_day ? (
          <span className="text-muted">All day</span>
        ) : (
          <>
            <span>{startsToday ? time(event.start) : "00:00"}</span>
            {event.end && <span className="block font-normal text-faint">{time(event.end)}</span>}
          </>
        )}
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-bold truncate">{event.title}</p>
        {(event.location || event.attendees > 1) && (
          <p className="text-xs text-muted truncate">
            {event.location}
            {event.location && event.attendees > 1 ? " · " : ""}
            {event.attendees > 1 ? `${event.attendees} people` : ""}
          </p>
        )}
      </div>
      {event.meet_link && (
        <a href={event.meet_link} target="_blank" rel="noreferrer" aria-label={`Join ${event.title} on Google Meet`}
          className="w-9 h-9 -my-1 rounded-full flex items-center justify-center text-primary hover:bg-surface-2 shrink-0">
          <Icon name="videocam" size={20} />
        </a>
      )}
    </li>
  );
}

export default function CalendarSection() {
  const calendar = useCalendarDays();
  const { connectGmail } = useAssistantMutations();
  const [error, setError] = useState("");
  const data = calendar.data;

  const reconnect = async () => {
    setError("");
    try {
      await connectGmail.mutateAsync();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (!data || data.status === "no_account") return null;

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center gap-2 px-1">
        <Icon name="event" size={18} className="text-muted" />
        <h2 className="text-sm font-bold flex-1">Calendar</h2>
      </div>

      {data.status === "needs_access" ? (
        <div className="card px-4 py-3 flex flex-col gap-3">
          <p className="text-sm text-muted">
            Let the assistant see your Google Calendar to put today&rsquo;s events in your briefing, find free time
            and add events you approve. Reconnect Google and tick the calendar box.
          </p>
          <button onClick={reconnect} disabled={connectGmail.isPending} className="btn-primary py-2 text-sm self-start px-4">
            Add my calendar
          </button>
          <FormError message={error} />
        </div>
      ) : data.status === "error" ? (
        <p className="card px-4 py-4 text-sm text-expense">{data.message || "Couldn't load your calendar right now."}</p>
      ) : (
        <div className="card overflow-hidden divide-y divide-line">
          {data.days.map((d, i) => (
            <div key={d.date}>
              <p className="px-4 pt-3 pb-1 text-xs font-bold text-muted">{dayLabel(d.date, i)}</p>
              {d.events.length ? (
                <ul className="divide-y divide-line">
                  {d.events.map((e, j) => <EventRow key={j} event={e} date={d.date} />)}
                </ul>
              ) : (
                <p className="px-4 pb-3 text-sm text-muted">Nothing on the calendar.</p>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
