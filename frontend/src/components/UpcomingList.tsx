import Icon from "@/components/ui/Icon";
import { naira, shortDate, todayInput } from "@/lib/format";
import type { UpcomingMoney } from "@/lib/types";

const DAY = 86400000;

function dueLabel(item: UpcomingMoney) {
  const days = Math.round((new Date(item.when).getTime() - new Date(todayInput()).getTime()) / DAY);
  const verb = item.what === "bill" ? "Due" : "Renews";
  if (days < 0) return `Was due ${shortDate(item.when)}`;
  if (days === 0) return `${verb} today`;
  if (days === 1) return `${verb} tomorrow`;
  return `${verb} ${shortDate(item.when)}`;
}

/** Bills and renewals the assistant found in the user's email. */
export default function UpcomingList({ items }: { items: UpcomingMoney[] }) {
  return (
    <ul className="card divide-y divide-line overflow-hidden">
      {items.map((u) => (
        <li key={`${u.what}-${u.id}`} className="flex items-center gap-3 px-4 py-3.5">
          <span className="w-10 h-10 rounded-full bg-surface-2 text-muted flex items-center justify-center shrink-0">
            <Icon name={u.what === "bill" ? "receipt_long" : "autorenew"} size={20} />
          </span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-bold truncate">{u.merchant || (u.what === "bill" ? "Bill" : "Subscription")}</p>
            <p className={`text-xs truncate ${u.when < todayInput() ? "text-warn font-semibold" : "text-muted"}`}>{dueLabel(u)}</p>
          </div>
          <span className="text-[15px] font-bold tabular-nums shrink-0">
            {u.amount === null ? "Amount not given" : u.currency === "NGN" ? naira(u.amount) : `${u.currency} ${u.amount.toLocaleString("en-NG")}`}
          </span>
        </li>
      ))}
    </ul>
  );
}
