"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Icon from "@/components/ui/Icon";
import { FormError } from "@/components/ui/States";
import { api } from "@/lib/api";
import { errorMessage } from "@/lib/format";
import { currentSubscription, pushSupport, turnOff, turnOn, type PushSupport } from "@/lib/push";

interface PushStatus {
  configured: boolean;
  public_key: string | null;
  devices: number;
}

type DeviceState = "loading" | "on" | "off" | "blocked" | PushSupport;

/** Turn notifications on for this phone or computer, so reminders arrive while Finora is closed. */
export default function NotificationsCard() {
  const queryClient = useQueryClient();
  const status = useQuery({
    queryKey: ["assistant", "push"],
    queryFn: async () => (await api.get<PushStatus>("/assistant/push")).data,
  });
  const [device, setDevice] = useState<DeviceState>("loading");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  const check = async () => {
    const support = pushSupport();
    if (support !== "ok") return setDevice(support);
    if (Notification.permission === "denied") return setDevice("blocked");
    const sub = await currentSubscription();
    setDevice(sub && Notification.permission === "granted" ? "on" : "off");
  };

  useEffect(() => {
    check();
  }, []);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
      await check();
      queryClient.invalidateQueries({ queryKey: ["assistant", "push"] });
    }
  };

  const enable = () => run(async () => {
    const ok = await turnOn(status.data!.public_key!);
    if (ok) {
      const res = (await api.post<{ sent: number }>("/assistant/push/test")).data;
      setNote(res.sent ? "Done. A test notification is on its way." : "Turned on, but the test didn't go through. Try again in a minute.");
    }
  });
  const test = () => run(async () => {
    const res = (await api.post<{ sent: number }>("/assistant/push/test")).data;
    setNote(res.sent ? "Sent. It should appear in a few seconds." : "Couldn't reach this device. Turn notifications off and on again.");
  });

  if (!status.data?.configured || device === "loading" || device === "unsupported") return null;

  return (
    <section className="card px-4 py-3 flex flex-col gap-2">
      <div className="flex items-start gap-3">
        <Icon name="notifications" size={22} className={device === "on" ? "text-income" : "text-primary"} />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-bold">{device === "on" ? "Notifications are on for this device" : "Get reminders on this device"}</p>
          <p className="text-xs text-muted mt-0.5">
            {device === "on" && "Reminders and your morning briefing arrive even when Finora is closed."}
            {device === "off" && "Reminders and your morning briefing arrive even when Finora is closed."}
            {device === "blocked" && "Notifications are blocked for Finora. Allow them in your browser's settings for this site, then come back."}
            {device === "ios-install" && (
              <>On iPhone, add Finora to your Home Screen first: tap <b>Share</b>, then <b>Add to Home Screen</b>. Open Finora from there and turn notifications on.</>
            )}
          </p>
        </div>
      </div>
      {device === "off" && (
        <button onClick={enable} disabled={busy} className="btn-primary py-2 text-sm self-start px-4">
          {busy ? "Turning on…" : "Turn on notifications"}
        </button>
      )}
      {device === "on" && (
        <div className="flex gap-2">
          <button onClick={test} disabled={busy} className="btn-ghost py-1.5 px-3 text-sm">Send a test</button>
          <button onClick={() => run(turnOff)} disabled={busy} className="btn-ghost py-1.5 px-3 text-sm">Turn off</button>
        </div>
      )}
      {note && <p className="text-xs text-income">{note}</p>}
      <FormError message={error} />
    </section>
  );
}
