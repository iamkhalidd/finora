export type TxType = "income" | "expense";

export interface User {
  id: number;
  name: string;
  email: string;
}

export interface Transaction {
  id: number;
  amount: number;
  type: TxType;
  category: string;
  notes: string | null;
  date: string;
}

export interface CategoryTotal {
  name: string;
  value: number;
  percentage: number;
}

export interface Summary {
  month: string;
  total_income: number;
  total_expenses: number;
  net: number;
  categories: CategoryTotal[];
}

export interface Budget {
  id: number;
  category: string;
  limit: number;
  spent: number;
}

export type Direction = "BUY" | "SELL";

export interface Trade {
  id: number;
  pair: string;
  direction: Direction;
  entry_price: number;
  exit_price: number | null;
  lot_size: number;
  stop_loss: number | null;
  take_profit: number | null;
  session: string;
  strategy: string | null;
  notes: string | null;
  p_l: number;
  date: string;
}

export interface TradeStats {
  total_trades: number;
  open_trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  total_p_l: number;
  profit_factor: number | null;
  avg_rr: number | null;
  best_trade: number | null;
  worst_trade: number | null;
}

export interface GroupStat {
  name: string;
  p_l: number;
  trades: number;
  wins: number;
  win_rate: number;
}

export interface TradeAnalytics {
  period: string;
  total_p_l: number;
  cumulative_p_l: { date: string; value: number }[];
  by_session: GroupStat[];
  by_strategy: GroupStat[];
  by_pair: GroupStat[];
}

export interface ImportedTransaction {
  id: number;
  status: "pending" | "unreadable";
  source: "email" | "paste" | "gmail";
  amount: number | null;
  type: TxType | null;
  description: string | null;
  bank: string | null;
  reference: string | null;
  occurred_at: string | null;
  suggested_category: string | null;
  subject: string | null;
  raw_excerpt: string | null;
  created_at: string;
}

export interface InboundAddress {
  enabled: boolean;
  address: string | null;
  last_received_at: string | null;
  confirmation: { code: string | null; link: string | null; received_at: string } | null;
}

export type AssistantActionStatus = "proposed" | "approved" | "rejected" | "executed" | "failed";

export interface AssistantSettings {
  enabled: boolean;
  timezone: string;
  briefing_time: string;
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  excluded_senders: string[];
  excluded_labels: string[];
}

export interface AssistantAction {
  id: number;
  kind: string;
  summary: string;
  status: AssistantActionStatus;
  requires_approval: boolean;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  source: "assistant" | "user" | "system";
  created_at: string;
  decided_at: string | null;
  executed_at: string | null;
}

export interface CalendarEvent {
  title: string;
  start: string; // local time, no zone
  end: string | null;
  all_day: boolean;
  location: string | null;
  attendees: number;
  meet_link: string | null;
  link: string | null;
}

export interface CalendarDays {
  status: "ready" | "needs_access" | "no_account" | "error";
  message: string | null;
  days: { date: string; events: CalendarEvent[] }[];
}

export interface ConnectedAccount {
  id: number;
  provider: string;
  account_email: string;
  scopes: string[];
  status: "active" | "error" | "revoked";
  last_sync_at: string | null;
  last_error: string | null;
  created_at: string;
}

export interface AssistantStatus {
  queue_configured: boolean;
  worker_last_seen: string | null;
  worker_online: boolean;
  encryption_configured: boolean;
  gmail_configured: boolean;
  ai_configured: boolean;
}

export interface AssistantEmail {
  id: number;
  account_id: number;
  thread_id: string;
  from_addr: string | null;
  from_name: string | null;
  subject: string | null;
  snippet: string | null;
  received_at: string;
  category: string | null;
  priority: "high" | "normal" | "low" | null;
  needs_reply: boolean;
  summary: string | null;
  done: boolean;
}

/** Something to do: added by the user, through the chat, or picked up from an email. */
export interface Task {
  id: number;
  title: string;
  notes: string | null;
  due_on: string | null;      // YYYY-MM-DD
  remind_at: string | null;   // local "YYYY-MM-DDTHH:MM", no zone
  status: "open" | "done" | "dismissed";
  source: "user" | "chat" | "email";
  overdue: boolean;
  email_id: number | null;
  email_subject: string | null;
  email_from: string | null;
  done_at: string | null;
}

export interface FollowUp {
  email_id: number;
  thread_id: string;
  subject: string;
  to: string;
  sent_at: string;
  days: number;
}

/** Money read from an email: a receipt (paid) or a bill (to pay). */
export interface MoneyItem {
  id: number;
  kind: "receipt" | "bill";
  merchant: string | null;
  amount: number | null;
  currency: string;
  items: string | null;
  paid_on: string | null;
  due_on: string | null;
  recurring: "weekly" | "monthly" | "yearly" | null;
  transaction_id: number | null;
  status: "open" | "matched" | "dismissed" | "duplicate";
  email_id: number;
}

export interface Subscription extends MoneyItem {
  next_charge: string | null;
  per_month: number;
}

export interface UpcomingMoney extends MoneyItem {
  when: string;
  what: "bill" | "renewal";
}

export interface MoneyOverview {
  upcoming: UpcomingMoney[];
  subscriptions: Subscription[];
  monthly_total: number;
  receipts: MoneyItem[];
}

export interface Briefing {
  id: number;
  local_date: string;
  content: string;
  created_at: string;
}

export interface ChatSummary {
  id: number;
  title: string;
  updated_at: string;
}

export interface ChatItem {
  id: number;
  role: "user" | "assistant" | "action";
  content: string;
  is_error: boolean;
  action: AssistantAction | null;
  created_at: string;
}

export interface Chat extends ChatSummary {
  messages: ChatItem[];
}

export interface GoalEntry {
  id: number;
  amount: number; // negative when money was taken back out
  date: string;
}

export interface Goal {
  id: number;
  name: string;
  target: number;
  deadline: string | null;
  saved: number;
  entries: GoalEntry[]; // the latest few, newest first
}

export interface CategoryInsight {
  name: string;
  spent: number;
  /** The rest are null without earlier months to compare with; forecast only for the current month */
  usual_by_now: number | null;
  usual_month: number | null;
  forecast: number | null;
  /** Much the same every month in a few payments, like rent. `usual_by_now` is then the whole month's */
  regular: boolean;
}

/** From the last payday to the next one. No figure without a recent salary, or once the next one is overdue. */
export type SafeToSpend =
  | { status: "no_pay" }
  | { status: "pay_due"; until: string }
  | {
      status: "ok"; since: string; until: string; days_left: number;
      received: number; spent: number; left: number; per_day: number;
      set_aside: { name: string; amount: number }[];
      /** Bills in another currency or without an amount, which the figure leaves out */
      not_counted: number;
    };

export interface Insights {
  month: string;
  is_current: boolean;
  income: number;
  spent: number;
  /** `complete` is false when the user started partway through that month */
  previous: { spent_by_now: number; spent: number; complete: boolean };
  forecast: { total: number; basis: "history" | "pace"; months: number } | null;
  /** Null for past months */
  safe_to_spend: SafeToSpend | null;
  upcoming: UpcomingMoney[];
  trend: { month: string; income: number; spent: number }[];
  daily: { day: number; spent: number | null; previous: number | null }[];
  categories: CategoryInsight[];
}
