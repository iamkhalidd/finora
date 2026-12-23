import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from "axios";
import { TRANSFER } from "@/lib/categories";
import { toLocalISO } from "@/lib/format";
import { estimatePnl, normalizePair } from "@/lib/trading";
import type { AssistantAction, AssistantEmail, AssistantSettings, Briefing, CalendarDays, CalendarEvent, Budget, Chat, ChatItem, ConnectedAccount, Goal, ImportedTransaction, MoneyItem, MoneyOverview, Subscription, Task, Trade, Transaction, UpcomingMoney } from "@/lib/types";
import { demoInsights } from "./insights";
import { DEMO_DATA } from "./mode";
import { seedDemo, type DemoState, type StoredImport } from "./seed";

// An in-browser stand-in for the FastAPI backend. Behaviour mirrors
// backend/app/api/v1/endpoints/*; keep the two in step when endpoints change.

let state: DemoState | null = null;

function load(): DemoState {
  if (state) return state;
  try {
    const saved = localStorage.getItem(DEMO_DATA);
    if (saved) return (state = JSON.parse(saved));
  } catch {
    // Corrupt or blocked storage: start over
  }
  state = seedDemo();
  save();
  return state;
}

function save() {
  try {
    localStorage.setItem(DEMO_DATA, JSON.stringify(state));
  } catch {
    // Storage blocked: the demo still works for this page view
  }
}

/** Forget the in-memory copy so the next request re-reads (or re-seeds) storage. */
export function resetDemoCache() {
  state = null;
}

class HttpError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

const notFound = (what: string) => new HttpError(404, `${what} not found`);
const byDateDesc = <T extends { date: string; id: number }>(a: T, b: T) => b.date.localeCompare(a.date) || b.id - a.id;
const round2 = (n: number) => Math.round(n * 100) / 100;
const clean = (s: unknown) => (typeof s === "string" ? s.trim() : "") || null;
const currentMonth = () => toLocalISO(new Date()).slice(0, 7);
const toDate = (v: unknown) => (typeof v === "string" && v ? v.slice(0, 19) : toLocalISO(new Date()));

// ── Transactions ───────────────────────────────────────────────

function spentByCategory(s: DemoState, month: string) {
  const out: Record<string, number> = {};
  for (const t of s.transactions) {
    if (t.type === "expense" && t.category !== TRANSFER && t.date.startsWith(month)) out[t.category] = (out[t.category] ?? 0) + t.amount;
  }
  return out;
}

function summary(s: DemoState, month: string) {
  const inMonth = s.transactions.filter((t) => t.date.startsWith(month));
  const total_income = inMonth.filter((t) => t.type === "income" && t.category !== TRANSFER).reduce((a, t) => a + t.amount, 0);
  const total_expenses = inMonth.filter((t) => t.type === "expense" && t.category !== TRANSFER).reduce((a, t) => a + t.amount, 0);
  const categories = Object.entries(spentByCategory(s, month))
    .sort((a, b) => b[1] - a[1])
    .map(([name, value]) => ({ name, value, percentage: total_expenses ? round2((value / total_expenses) * 100) : 0 }));
  return { month, total_income, total_expenses, net: total_income - total_expenses, categories };
}

// ── Trades ─────────────────────────────────────────────────────

function resolvePnl(t: Trade, explicit: unknown): number {
  if (t.exit_price == null) return 0;
  if (typeof explicit === "number") return round2(explicit);
  const estimate = estimatePnl(t.pair, t.direction, t.entry_price, t.exit_price, t.lot_size);
  if (estimate === null) throw new HttpError(422, `Can't auto-calculate P&L for ${t.pair}. Enter the profit/loss from your broker.`);
  return estimate;
}

function plannedRR(t: Trade) {
  if (!t.stop_loss || !t.take_profit) return null;
  const risk = Math.abs(t.entry_price - t.stop_loss);
  return risk > 0 ? Math.abs(t.take_profit - t.entry_price) / risk : null;
}

function tradeStats(s: DemoState) {
  const closed = s.trades.filter((t) => t.exit_price != null);
  const wins = closed.filter((t) => t.p_l > 0).map((t) => t.p_l);
  const losses = closed.filter((t) => t.p_l < 0).map((t) => t.p_l);
  const rr = closed.map(plannedRR).filter((r): r is number => r !== null);
  const grossLoss = Math.abs(losses.reduce((a, b) => a + b, 0));
  return {
    total_trades: closed.length,
    open_trades: s.trades.length - closed.length,
    wins: wins.length,
    losses: losses.length,
    win_rate: closed.length ? Math.round((wins.length / closed.length) * 1000) / 10 : 0,
    total_p_l: round2(closed.reduce((a, t) => a + t.p_l, 0)),
    profit_factor: grossLoss ? round2(wins.reduce((a, b) => a + b, 0) / grossLoss) : null,
    avg_rr: rr.length ? round2(rr.reduce((a, b) => a + b, 0) / rr.length) : null,
    best_trade: closed.length ? Math.max(...closed.map((t) => t.p_l)) : null,
    worst_trade: closed.length ? Math.min(...closed.map((t) => t.p_l)) : null,
  };
}

const PERIOD_DAYS: Record<string, number> = { week: 7, month: 30, "3m": 90, year: 365 };

function analytics(s: DemoState, period: string) {
  const since = PERIOD_DAYS[period] ? toLocalISO(new Date(Date.now() - PERIOD_DAYS[period] * 86400000)) : "";
  const trades = s.trades
    .filter((t) => t.exit_price != null && t.date >= since)
    .sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  let running = 0;
  const cumulative_p_l = trades.map((t) => ({ date: t.date.slice(0, 10), value: round2((running += t.p_l)) }));
  const group = (key: (t: Trade) => string) => {
    const buckets = new Map<string, { name: string; p_l: number; trades: number; wins: number }>();
    for (const t of trades) {
      const name = key(t);
      const b = buckets.get(name) ?? { name, p_l: 0, trades: 0, wins: 0 };
      b.p_l += t.p_l;
      b.trades += 1;
      b.wins += t.p_l > 0 ? 1 : 0;
      buckets.set(name, b);
    }
    return [...buckets.values()]
      .map((b) => ({ ...b, p_l: round2(b.p_l), win_rate: Math.round((b.wins / b.trades) * 1000) / 10 }))
      .sort((a, b) => b.p_l - a.p_l);
  };
  return {
    period,
    total_p_l: round2(running),
    cumulative_p_l,
    by_session: group((t) => t.session || "Unknown"),
    by_strategy: group((t) => t.strategy || "Untagged"),
    by_pair: group((t) => t.pair),
  };
}

// ── Bank alerts ────────────────────────────────────────────────

const KEYWORDS: [RegExp, string][] = [
  [/bolt|uber|taxify|indrive|brt|keke/i, "Transport"],
  [/shoprite|spar|chicken republic|kfc|domino|market|eatery/i, "Food & Groceries"],
  [/mtn|airtel|glo|9mobile|data|airtime/i, "Airtime & Data"],
  [/dstv|gotv|netflix|spotify|showmax/i, "Subscriptions"],
  [/total|mobil|conoil|filling|petrol|fuel/i, "Fuel & Generator"],
  [/ikedc|ekedc|electric|prepaid/i, "Electricity"],
  [/salary|payroll/i, "Salary"],
];
const BANKS = ["GTBank", "Kuda", "Access", "OPay", "Zenith", "UBA", "First Bank", "Moniepoint", "PalmPay", "Wema"];

function parseAlert(text: string): Partial<ImportedTransaction> | null {
  const amount = text.match(/(?:NGN|₦|\bN)\s?([\d,]+(?:\.\d{1,2})?)/i);
  const type = /\bcredit|\bcr\b/i.test(text) ? "income" : /\bdebit|\bdr\b/i.test(text) ? "expense" : null;
  if (!amount || !type) return null;
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  const narration = text.match(/(?:narration|description|desc|remarks?)\s*[:\-]\s*(.+)/i)?.[1]?.trim();
  const description = (narration ?? lines[0] ?? "").slice(0, 200);
  const suggested = KEYWORDS.find(([re, cat]) => re.test(description) && (cat === "Salary") === (type === "income"))?.[1] ?? null;
  return {
    amount: Number(amount[1].replace(/,/g, "")),
    type,
    description,
    bank: BANKS.find((b) => text.toLowerCase().includes(b.toLowerCase())) ?? null,
    suggested_category: suggested,
    subject: lines[0]?.slice(0, 300) ?? null,
  };
}

// ── Router ─────────────────────────────────────────────────────

type Body = Record<string, unknown>;

function route(method: string, path: string, params: Record<string, string>, body: Body): unknown {
  const s = load();
  const seg = path.replace(/^\/+|\/+$/g, "").split("/");
  const id = Number(seg[1]);
  const newId = () => s.nextId++;

  // Auth and profile
  if (seg[0] === "auth") return { detail: "ok" };
  if (seg[0] === "users") {
    if (method === "get") return s.user;
    if (method === "put") return (s.user = { ...s.user, name: clean(body.name) ?? s.user.name });
    return { detail: "Password updated" };
  }

  if (seg[0] === "transactions") {
    if (seg[1] === "summary") return summary(s, params.month || currentMonth());
    if (!seg[1]) {
      if (method === "post") {
        const tx: Transaction = { id: newId(), amount: Number(body.amount), type: body.type as Transaction["type"], category: String(body.category).trim(), notes: clean(body.notes), date: toDate(body.date) };
        s.transactions.push(tx);
        return tx;
      }
      let list = [...s.transactions].sort(byDateDesc);
      if (params.month) list = list.filter((t) => t.date.startsWith(params.month));
      if (params.type) list = list.filter((t) => t.type === params.type);
      const q = params.q?.trim().toLowerCase();
      if (q) list = list.filter((t) => t.category.toLowerCase().includes(q) || t.notes?.toLowerCase().includes(q));
      return params.limit ? list.slice(0, Number(params.limit)) : list;
    }
    const tx = s.transactions.find((t) => t.id === id);
    if (!tx) throw notFound("Transaction");
    if (method === "get") return tx;
    if (method === "delete") {
      s.transactions = s.transactions.filter((t) => t.id !== id);
      return { detail: "Transaction deleted successfully" };
    }
    Object.assign(tx, {
      ...(body.amount != null && { amount: Number(body.amount) }),
      ...(body.type != null && { type: body.type }),
      ...(body.category != null && { category: String(body.category).trim() }),
      ...("notes" in body && { notes: clean(body.notes) }),
      ...(body.date != null && { date: toDate(body.date) }),
    });
    return tx;
  }

  if (seg[0] === "budgets") {
    const month = params.month || currentMonth();
    const withSpent = (b: Omit<Budget, "spent">): Budget => ({ ...b, spent: spentByCategory(s, month)[b.category] ?? 0 });
    if (!seg[1]) {
      if (method === "post") {
        if (s.budgets.some((b) => b.category === body.category)) throw new HttpError(400, "You already have a budget for this category");
        const b = { id: newId(), category: String(body.category), limit: Number(body.limit) };
        s.budgets.push(b);
        return withSpent(b);
      }
      return [...s.budgets].sort((a, b) => a.category.localeCompare(b.category)).map(withSpent);
    }
    const b = s.budgets.find((x) => x.id === id);
    if (!b) throw notFound("Budget");
    if (method === "delete") {
      s.budgets = s.budgets.filter((x) => x.id !== id);
      return { detail: "Budget deleted successfully" };
    }
    b.limit = Number(body.limit);
    return withSpent(b);
  }

  if (seg[0] === "insights") {
    const today = params.today || toLocalISO(new Date()).slice(0, 10);
    const month = params.month || today.slice(0, 7);
    const categoryOf = (text: string) => KEYWORDS.find(([re]) => re.test(text))?.[1] ?? null;
    return demoInsights(s.transactions, month, today, demoMoney(s.assistant?.moneyHidden, 70).overview.upcoming, categoryOf);
  }

  if (seg[0] === "goals") {
    const goals = (s.goals ??= demoGoals(newId));
    const details = () => ({ name: String(body.name).trim().replace(/\s+/g, " "), target: Number(body.target), deadline: clean(body.deadline) });
    if (!seg[1]) {
      if (method === "get") return goals;
      const goal: Goal = { id: newId(), ...details(), saved: 0, entries: [] };
      goals.push(goal);
      return goal;
    }
    const goal = goals.find((g) => g.id === id);
    if (!goal) throw notFound("Goal");
    if (method === "delete" && !seg[2]) {
      s.goals = goals.filter((g) => g.id !== id);
      return { detail: "Goal deleted successfully" };
    }
    if (seg[2] !== "entries") return Object.assign(goal, details());
    if (method === "delete") {
      const entry = goal.entries.find((e) => e.id === Number(seg[3]));
      if (!entry) throw notFound("Entry");
      if (round2(goal.saved - entry.amount) < 0) throw new HttpError(400, "Some of this money was taken out later. Remove that entry first");
      goal.saved = round2(goal.saved - entry.amount);
      goal.entries = goal.entries.filter((e) => e !== entry);
      return goal;
    }
    const amount = Number(body.amount);
    if (round2(goal.saved + amount) < 0) throw new HttpError(400, "That's more than you've saved for this goal");
    goal.saved = round2(goal.saved + amount);
    goal.entries = [{ id: newId(), amount, date: String(body.date) }, ...goal.entries].slice(0, 10);
    return goal;
  }

  if (seg[0] === "trades") {
    if (seg[1] === "stats") return tradeStats(s);
    if (seg[1] === "analytics") return analytics(s, params.period || "3m");
    if (!seg[1]) {
      if (method === "post") {
        const t: Trade = {
          id: newId(), pair: normalizePair(String(body.pair)) || String(body.pair).toUpperCase(),
          direction: body.direction as Trade["direction"], entry_price: Number(body.entry_price),
          exit_price: body.exit_price == null ? null : Number(body.exit_price), lot_size: Number(body.lot_size),
          stop_loss: body.stop_loss == null ? null : Number(body.stop_loss), take_profit: body.take_profit == null ? null : Number(body.take_profit),
          session: String(body.session ?? ""), strategy: clean(body.strategy), notes: clean(body.notes), p_l: 0, date: toDate(body.date),
        };
        t.p_l = resolvePnl(t, body.p_l);
        s.trades.push(t);
        return t;
      }
      let list = [...s.trades].sort(byDateDesc);
      if (params.status === "open") list = list.filter((t) => t.exit_price == null);
      if (params.status === "closed") list = list.filter((t) => t.exit_price != null);
      return list;
    }
    const t = s.trades.find((x) => x.id === id);
    if (!t) throw notFound("Trade");
    if (method === "get") return t;
    if (method === "delete") {
      s.trades = s.trades.filter((x) => x.id !== id);
      return { detail: "Trade deleted successfully" };
    }
    const { p_l: explicit, ...changes } = body;
    const nullable = new Set(["exit_price", "stop_loss", "take_profit", "strategy", "notes"]);
    for (const [field, value] of Object.entries(changes)) {
      if (value === undefined || (value === null && !nullable.has(field))) continue;
      const v = field === "pair" ? normalizePair(String(value)) || String(value).toUpperCase()
        : field === "strategy" || field === "notes" ? clean(value)
        : field === "date" ? toDate(value) : value;
      (t as unknown as Record<string, unknown>)[field] = v;
    }
    const priceChanged = ["pair", "direction", "entry_price", "exit_price", "lot_size"].some((f) => f in changes);
    if (explicit != null || priceChanged) t.p_l = resolvePnl(t, explicit);
    return t;
  }

  if (seg[0] === "imports") {
    const open = (i: StoredImport): i is ImportedTransaction => i.status === "pending" || i.status === "unreadable";
    if (seg[1] === "address") {
      return { enabled: true, address: "ada.k7m2demo@finora.example", last_received_at: toLocalISO(new Date(Date.now() - 3 * 3600000)), confirmation: null };
    }
    if (seg[1] === "paste") {
      const parsed = parseAlert(String(body.text ?? ""));
      if (!parsed) throw new HttpError(422, "Couldn't find an amount and whether it's a debit or credit in that text.");
      const now = toLocalISO(new Date());
      const item: ImportedTransaction = {
        id: newId(), status: "pending", source: "paste", reference: null, raw_excerpt: null,
        occurred_at: now, created_at: now, amount: null, type: null, description: null, bank: null, suggested_category: null, subject: null,
        ...parsed,
      };
      s.imports.unshift(item);
      return { duplicate: false, item };
    }
    const approveItem = (item: StoredImport, b: Body) => {
      const tx: Transaction = {
        id: newId(), amount: Number(b.amount ?? item.amount), type: (b.type ?? item.type) as Transaction["type"],
        category: String(b.category ?? item.suggested_category).trim(),
        notes: clean(b.notes !== undefined && b.notes !== null ? b.notes : item.description?.slice(0, 200)),
        date: toDate(b.date ?? item.occurred_at),
      };
      s.transactions.push(tx);
      item.status = "approved";
      return item;
    };
    if (seg[1] === "approve-suggested") {
      const ready = s.imports.filter((i) => i.status === "pending" && i.suggested_category);
      ready.forEach((i) => approveItem(i, {}));
      return { approved: ready.length };
    }
    if (!seg[1]) return s.imports.filter(open).sort((a, b) => (b.occurred_at ?? "").localeCompare(a.occurred_at ?? ""));
    const item = s.imports.find((i) => i.id === id);
    if (!item) throw notFound("Imported transaction");
    if (seg[2] === "dismiss") {
      item.status = "dismissed";
      return item;
    }
    if (!open(item)) throw new HttpError(400, "This item was already handled");
    return approveItem(item, body);
  }

  if (seg[0] === "assistant") {
    const a = (s.assistant ??= seedAssistant(newId));
    // Demo data saved before Gmail support has no mailbox yet
    if (!a.accounts) Object.assign(a, seedMailbox(newId));
    const accounts = a.accounts!;
    const emails = a.emails!;
    const now = new Date().toISOString();
    if (seg[1] === "status") {
      return {
        queue_configured: true, worker_last_seen: now, worker_online: true, encryption_configured: true,
        gmail_configured: true, ai_configured: true,
      };
    }
    if (seg[1] === "google") {
      throw new HttpError(400, "Connecting Gmail isn't available in the demo. Sign up to connect your own inbox.");
    }
    if (seg[1] === "inbox") {
      if (!seg[2]) {
        const view = params.view ?? "needs_reply";
        return emails
          .filter((e) => view === "all" || (!e.done && (view === "important" ? e.priority === "high" : e.needs_reply)))
          .sort((x, y) => y.received_at.localeCompare(x.received_at));
      }
      const email = emails.find((e) => e.id === Number(seg[2]));
      if (!email) throw notFound("Email");
      if (seg[3] === "done") {
        email.done = true;
        return email;
      }
      return demoDraft(a, email, typeof body.instructions === "string" ? body.instructions : "", newId);
    }
    if (seg[1] === "chats") {
      const chats = (a.chats ??= []);
      if (!seg[2]) {
        if (method === "get") return [...chats].sort((x, y) => y.updated_at.localeCompare(x.updated_at)).map(({ id, title, updated_at }) => ({ id, title, updated_at }));
        const content = String(body.content ?? "").trim();
        const chat: Chat = { id: newId(), title: content.length > 60 ? content.slice(0, 57) + "…" : content, updated_at: now, messages: [] };
        chats.push(chat);
        demoChatTurn(s, a, chat, content, newId);
        return chat;
      }
      const chat = chats.find((c) => c.id === Number(seg[2]));
      if (!chat) throw notFound("Chat");
      if (method === "delete") {
        a.chats = chats.filter((c) => c !== chat);
        return null;
      }
      if (method === "post") demoChatTurn(s, a, chat, String(body.content ?? "").trim(), newId);
      // Cards show the action's current state
      chat.messages = chat.messages.map((m) => (m.action ? { ...m, action: a.actions.find((x) => x.id === m.action!.id) ?? m.action } : m));
      return chat;
    }
    if (seg[1] === "calendar") {
      const day = (offset: number, hhmm: string) => `${toLocalISO(new Date(Date.now() + offset * 86400000)).slice(0, 10)}T${hhmm}:00`;
      const ev = (title: string, offset: number, from: string, to: string, extra: Partial<CalendarEvent> = {}): CalendarEvent => ({
        title, start: day(offset, from), end: day(offset, to), all_day: false, location: null, attendees: 0, meet_link: null, link: null, ...extra,
      });
      const today = toLocalISO(new Date()).slice(0, 10);
      const tomorrow = toLocalISO(new Date(Date.now() + 86400000)).slice(0, 10);
      return {
        status: "ready", message: null,
        days: [
          { date: today, events: [
            ev("Team standup", 0, "09:00", "09:30", { attendees: 6, meet_link: "https://meet.google.com/" }),
            ev("Lunch with Kemi", 0, "13:00", "14:00", { location: "Bukka Hut, Lekki" }),
            ev("Gym", 0, "18:30", "19:30"),
          ] },
          { date: tomorrow, events: [
            ev("Rent review meeting", 1, "11:00", "12:00", { location: "Landmark Realty office", attendees: 2 }),
          ] },
        ],
      } satisfies CalendarDays;
    }
    if (seg[1] === "money") {
      const hidden = (a.moneyHidden ??= []);
      if (seg[3] === "dismiss") {
        const item = demoMoney().all.find((m) => m.id === Number(seg[2]));
        if (!item) throw notFound("Item");
        hidden.push(item.id);
        return { ...item, status: "dismissed" };
      }
      return demoMoney(hidden).overview;
    }
    if (seg[1] === "push") return { configured: false, public_key: null, devices: 0 };
    if (seg[1] === "tasks") {
      const tasks = (a.tasks ??= demoTasks(newId));
      const today = toLocalISO(new Date()).slice(0, 10);
      const shape = (t: Task): Task => ({ ...t, overdue: t.status === "open" && !!t.due_on && t.due_on < today });
      const at = (date: string | null, hhmm: unknown) => (typeof hhmm === "string" && hhmm ? `${date ?? today}T${hhmm}` : null);
      if (seg[2] === "reminders") {
        const now = toLocalISO(new Date()).slice(0, 16);
        const due = tasks.filter((t) => t.status === "open" && t.remind_at && t.remind_at <= now && !(t as Task & { reminded?: boolean }).reminded);
        due.forEach((t) => Object.assign(t, { reminded: true }));
        return due.map(shape);
      }
      if (!seg[2]) {
        if (method === "post") {
          const title = String(body.title ?? "").trim().replace(/\s+/g, " ");
          if (!title) throw new HttpError(400, "A task needs a title");
          const due_on = typeof body.due_on === "string" && body.due_on ? body.due_on : null;
          const task: Task = {
            id: newId(), title, notes: null, due_on, remind_at: at(due_on, body.remind_time), status: "open", source: "user",
            overdue: false, email_id: null, email_subject: null, email_from: null, done_at: null,
          };
          tasks.push(task);
          return shape(task);
        }
        const recent = Date.now() - 3 * 86400000;
        const order = (t: Task) => [t.status !== "open" ? 1 : 0, t.due_on ?? "9999", t.remind_at ?? "9999", String(t.id).padStart(12, "0")].join("|");
        return tasks
          .filter((t) => t.status === "open" || (t.status === "done" && t.done_at && Date.parse(t.done_at) >= recent))
          .sort((x, y) => order(x).localeCompare(order(y)))
          .map(shape);
      }
      const task = tasks.find((t) => t.id === Number(seg[2]));
      if (!task) throw new HttpError(400, "No such task");
      if (typeof body.status === "string") {
        task.status = body.status as Task["status"];
        task.done_at = task.status === "open" ? null : now;
      }
      if (typeof body.title === "string" && body.title.trim()) task.title = body.title.trim();
      if ("due_on" in body) task.due_on = (body.due_on as string) || null;
      if ("remind_time" in body) task.remind_at = at(task.due_on, body.remind_time);
      return shape(task);
    }
    if (seg[1] === "follow-ups") {
      if (seg[3] === "nudge") {
        const nudge: AssistantAction = {
          id: newId(), kind: "email.send", summary: "Follow up with accounts@brightlabs.ng: Invoice #204 for the website work",
          status: "proposed", requires_approval: true, result: null, error: null, source: "assistant", created_at: now,
          decided_at: null, executed_at: null,
          payload: {
            email_id: -1, to: "accounts@brightlabs.ng", subject: "Invoice #204 for the website work",
            body: "Hi,\n\nJust checking that invoice #204 for the website work reached you. Let me know if you need anything else from me.\n\nThanks,\nAda",
          },
        };
        a.actions.push(nudge);
        return nudge;
      }
      return [{
        email_id: -1, thread_id: "demo-t9", subject: "Invoice #204 for the website work", to: "accounts@brightlabs.ng",
        sent_at: new Date(Date.now() - 4 * 86400000).toISOString(), days: 4,
      }];
    }
    if (seg[1] === "briefing") {
      if (method === "post") {
        const open = emails.filter((e) => !e.done && e.needs_reply).length;
        a.briefing = {
          id: newId(), local_date: now.slice(0, 10), created_at: now,
          content: `${open} emails need a reply today${open ? `, starting with ${emails.find((e) => !e.done && e.needs_reply)?.from_name}` : ""}. ` +
            "Your MTN bill of ₦12,500 is due Thursday. BrightLabs still hasn't answered about invoice #204 (4 days).",
        };
      }
      return a.briefing ?? null;
    }
    if (seg[1] === "settings") {
      if (method === "put") {
        const next = { ...a.settings };
        for (const key of Object.keys(next) as (keyof AssistantSettings)[]) {
          if (body[key] !== undefined) (next as Record<string, unknown>)[key] = body[key];
        }
        next.excluded_senders = (next.excluded_senders ?? []).map((x) => String(x).trim().toLowerCase()).filter(Boolean);
        a.settings = next;
      }
      return a.settings;
    }
    if (seg[1] === "accounts") {
      if (!seg[2]) return accounts;
      const account = accounts.find((x) => x.id === Number(seg[2]));
      if (!account) throw notFound("Account");
      if (method === "delete") {
        a.accounts = accounts.filter((x) => x !== account);
        a.emails = emails.filter((e) => e.account_id !== account.id);
        return null;
      }
      account.last_sync_at = now;
      return { queued: false, new: 0, triaged: 0, error: null };
    }
    if (seg[1] === "actions") {
      if (!seg[2]) {
        const list = params.status ? a.actions.filter((x) => x.status === params.status) : a.actions;
        return [...list].sort((x, y) => y.created_at.localeCompare(x.created_at) || y.id - x.id);
      }
      const action = a.actions.find((x) => x.id === Number(seg[2]));
      if (!action) throw notFound("Action");
      if (method === "patch") {
        if (action.status !== "proposed" || action.kind !== "email.send") throw new HttpError(400, "Only waiting replies can be edited");
        action.payload = { ...action.payload, body: String(body.body ?? "").trim() };
        return action;
      }
      if (action.status !== "proposed") throw new HttpError(400, "This action was already handled");
      action.decided_at = now;
      const original = emails.find((e) => e.id === action.payload.email_id);
      if (original && seg[3] !== "reject") original.done = true;
      if (seg[3] === "reject") {
        action.status = "rejected";
      } else {
        // Nothing leaves the demo: approved actions just complete
        action.status = "executed";
        action.executed_at = now;
        action.result = {};
      }
      return action;
    }
  }

  throw new HttpError(404, "Not found");
}

type DemoAssistant = NonNullable<DemoState["assistant"]>;

/** Receipts, bills and subscriptions "read from email" in the demo, dated around today. */
function demoMoney(hidden: number[] = [], days = 7) {
  const iso = (days: number) => toLocalISO(new Date(Date.now() + days * 86400000)).slice(0, 10);
  const base = { currency: "NGN", items: null, paid_on: null, due_on: null, recurring: null, transaction_id: null, status: "open" as const };
  const all: MoneyItem[] = [
    { ...base, id: -101, email_id: -101, kind: "bill", merchant: "MTN", amount: 12500, items: "Postpaid line, December", due_on: iso(3) },
    { ...base, id: -102, email_id: -102, kind: "receipt", merchant: "Netflix", amount: 4400, items: "Standard plan", paid_on: iso(-28), recurring: "monthly" },
    { ...base, id: -103, email_id: -103, kind: "receipt", merchant: "Apple", amount: 1300, items: "iCloud+ 50 GB", paid_on: iso(-12), recurring: "monthly" },
    { ...base, id: -104, email_id: -104, kind: "receipt", merchant: "Chowdeck", amount: 6200, items: "Jollof rice and chicken", paid_on: iso(-1), transaction_id: -1, status: "matched" },
    { ...base, id: -105, email_id: -105, kind: "receipt", merchant: "Bolt", amount: 3150, items: "Trip to Lekki", paid_on: iso(-2), transaction_id: -2, status: "matched" },
  ];
  const shown = all.filter((m) => !hidden.includes(m.id));
  const subscriptions: Subscription[] = shown.filter((m) => m.recurring).map((m) => ({ ...m, next_charge: iso(m.id === -102 ? 2 : 18), per_month: m.amount ?? 0 }));
  const upcoming: UpcomingMoney[] = [
    ...shown.filter((m) => m.kind === "bill").map((m) => ({ ...m, when: m.due_on!, what: "bill" as const })),
    ...subscriptions.filter((s) => s.next_charge! <= iso(days)).map((s) => ({ ...s, when: s.next_charge!, what: "renewal" as const })),
  ].sort((x, y) => x.when.localeCompare(y.when));
  const overview: MoneyOverview = {
    upcoming, subscriptions,
    monthly_total: subscriptions.reduce((t, s) => t + s.per_month, 0),
    receipts: shown.filter((m) => m.kind === "receipt"),
  };
  return { all, overview };
}

function demoGoals(newId: () => number): Goal[] {
  const date = (days: number) => toLocalISO(new Date(Date.now() + days * 86400000)).slice(0, 10);
  const goal = (name: string, target: number, deadline: string | null, amounts: [number, number][]): Goal => ({
    id: newId(), name, target, deadline,
    saved: amounts.reduce((sum, [amount]) => sum + amount, 0),
    entries: amounts.map(([amount, ago]) => ({ id: newId(), amount, date: date(-ago) })),
  });
  return [
    goal("Next year's rent", 1000000, date(200), [[80000, 6], [80000, 36], [100000, 67]]),
    goal("New laptop", 650000, null, [[50000, 12], [-20000, 30], [215000, 58]]),
  ];
}

function demoTasks(newId: () => number): Task[] {
  const day = (offset: number) => toLocalISO(new Date(Date.now() + offset * 86400000)).slice(0, 10);
  const base = { notes: null, overdue: false, email_id: null, email_subject: null, email_from: null, done_at: null, status: "open" as const };
  return [
    { ...base, id: newId(), title: "Send the signed tenancy form", due_on: day(1), remind_at: null, source: "email",
      email_id: -2, email_subject: "Tenancy renewal documents", email_from: "Landmark Realty" },
    { ...base, id: newId(), title: "Call mum", due_on: null, remind_at: `${day(0)}T19:00`, source: "chat" },
    { ...base, id: newId(), title: "Renew driver's licence", due_on: day(-2), remind_at: null, source: "user" },
  ];
}

function demoDraft(a: DemoAssistant, email: AssistantEmail, instructions: string, newId: () => number): AssistantAction {
  const who = email.from_name || email.from_addr || "them";
  const draft: AssistantAction = {
    id: newId(), kind: "email.send", summary: `Reply to ${who}: ${email.subject ?? "(no subject)"}`, status: "proposed",
    requires_approval: true, result: null, error: null, source: "assistant", created_at: new Date().toISOString(),
    decided_at: null, executed_at: null,
    payload: {
      email_id: email.id, to: email.from_addr, subject: email.subject,
      body: `Hi ${who.split(" ")[0]},\n\nThanks for your email. ${instructions.trim() || "I'll get back to you on this shortly."}\n\nBest,\nAda`,
    },
  };
  a.actions.push(draft);
  return draft;
}

const naira = (n: number) => "₦" + Math.round(n).toLocaleString("en-NG");

/** The demo has no AI: it answers a few kinds of question from the sample data. */
function demoChatTurn(s: DemoState, a: DemoAssistant, chat: Chat, content: string, newId: () => number) {
  const now = new Date().toISOString();
  const add = (item: Omit<ChatItem, "id" | "created_at" | "is_error">) =>
    chat.messages.push({ id: newId(), created_at: now, is_error: false, ...item });
  add({ role: "user", content, action: null });
  chat.updated_at = now;

  const q = content.toLowerCase();
  const open = (a.emails ?? []).filter((e) => !e.done && e.needs_reply);
  const month = toLocalISO(new Date()).slice(0, 7);
  const target = open.find((e) => (e.from_name ?? "").toLowerCase().split(" ").some((w) => w.length > 2 && q.includes(w)));

  if (target && /\b(reply|tell|answer|respond|say)\b/.test(q)) {
    const action = demoDraft(a, target, "", newId);
    add({ role: "action", content: "", action });
    add({ role: "assistant", content: `I've drafted a reply to ${target.from_name}. Check it, change anything you like, and press Send.`, action: null });
  } else if (/budget/.test(q)) {
    const spent = spentByCategory(s, month);
    const lines = s.budgets.map((b) => {
      const used = spent[b.category] ?? 0;
      return `- ${b.category}: ${naira(used)} of ${naira(b.limit)}${used > b.limit ? " (over)" : ""}`;
    });
    const over = s.budgets.filter((b) => (spent[b.category] ?? 0) > b.limit).length;
    add({ role: "assistant", content: `${over ? `You're over on ${over} budget${over > 1 ? "s" : ""}.` : "You're within all your budgets."}\n${lines.join("\n")}`, action: null });
  } else if (/spen|money|cost|expens/.test(q)) {
    const sum = summary(s, month);
    const top = sum.categories.slice(0, 3).map((c) => `- ${c.name}: ${naira(c.value)}`).join("\n");
    add({ role: "assistant", content: `You've spent ${naira(sum.total_expenses)} this month against ${naira(sum.total_income)} income. Biggest categories:\n${top}`, action: null });
  } else if (/answered|waiting|follow/.test(q)) {
    add({ role: "assistant", content: "BrightLabs (accounts@brightlabs.ng) hasn't answered your email about invoice #204 for 4 days.", action: null });
  } else if (/reply|need|inbox|email/.test(q)) {
    add({
      role: "assistant",
      content: open.length
        ? `${open.length} email${open.length > 1 ? "s" : ""} need${open.length > 1 ? "" : "s"} your reply:\n${open.map((e) => `- ${e.from_name}: ${e.summary}`).join("\n")}\nSay "reply to ${open[0].from_name?.split(" ")[0]}" and I'll draft one.`
        : "Nothing needs your reply right now.",
      action: null,
    });
  } else {
    add({ role: "assistant", content: "In the demo I can show what needs a reply, draft a reply (try \"reply to Tolu\"), and look at your spending and budgets. Sign up to ask anything about your own email and money.", action: null });
  }
}

function seedMailbox(newId: () => number): { accounts: ConnectedAccount[]; emails: AssistantEmail[]; briefing: Briefing } {
  const at = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60000).toISOString();
  const accountId = newId();
  const email = (
    from_name: string, from_addr: string, subject: string, summary: string, minutesAgo: number,
    priority: AssistantEmail["priority"], needs_reply: boolean, category: string,
  ): AssistantEmail => ({
    id: newId(), account_id: accountId, thread_id: `demo-${newId()}`, from_addr, from_name, subject, snippet: summary,
    received_at: at(minutesAgo), category, priority, needs_reply, summary, done: false,
  });
  return {
    accounts: [{
      id: accountId, provider: "google", account_email: "ada.demo@gmail.com", scopes: [], status: "active",
      last_sync_at: at(6), last_error: null, created_at: at(60 * 24 * 3),
    }],
    emails: [
      email("Tolu Adeyemi", "tolu@example.com", "Concert refund", "Asks you to confirm you got the ₦50,000 refund.", 40, "high", true, "needs_reply"),
      email("Kemi from Landmark Realty", "kemi@landmarkrealty.ng", "Rent review meeting", "Wants to meet Friday or Monday to discuss the new rent.", 180, "high", true, "needs_reply"),
      email("Chidi Okafor", "chidi@example.com", "Saturday football?", "Asks if you're joining the 5-a-side game on Saturday.", 400, "normal", true, "needs_reply"),
      email("MTN Nigeria", "billing@mtn.ng", "Your bill is ready", "₦12,500 due on Thursday.", 600, "normal", false, "fyi"),
    ],
    briefing: {
      id: newId(), local_date: at(0).slice(0, 10), created_at: at(300),
      content: "3 emails need a reply: Tolu wants you to confirm the concert refund, Kemi from Landmark Realty wants to set a rent review meeting, and Chidi asks about Saturday football. Your MTN bill of ₦12,500 is due Thursday.",
    },
  };
}

function seedAssistant(newId: () => number): NonNullable<DemoState["assistant"]> {
  const at = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60000).toISOString();
  const action = (kind: string, summary: string, status: AssistantAction["status"], minutesAgo: number): AssistantAction => ({
    id: newId(), kind, summary, status, requires_approval: status === "proposed", payload: {}, result: status === "executed" ? {} : null,
    error: null, source: "assistant", created_at: at(minutesAgo), decided_at: null, executed_at: status === "executed" ? at(minutesAgo) : null,
  });
  return {
    settings: {
      enabled: true, timezone: "Africa/Lagos", briefing_time: "06:00", quiet_hours_start: "22:00", quiet_hours_end: "07:00",
      excluded_senders: [], excluded_labels: [],
    },
    actions: [
      {
        ...action("email.send", "Reply to Tolu Adeyemi: Concert refund", "proposed", 25),
        payload: { to: "tolu@example.com", subject: "Concert refund", body: "Hi Tolu,\n\nYes, the ₦50,000 refund arrived this morning. Thanks for sorting it out so quickly.\n\nBest,\nAda" },
      },
      {
        ...action("calendar.create", "Add to calendar: Rent review with Landmark Realty (Fri, 16:00–17:00)", "proposed", 90),
        payload: (() => {
          const friday = new Date();
          friday.setDate(friday.getDate() + ((5 - friday.getDay() + 7) % 7 || 7));
          const day = toLocalISO(friday).slice(0, 10);
          return { title: "Rent review with Landmark Realty", start: `${day}T16:00:00`, end: `${day}T17:00:00`, all_day: false, location: "Landmark Realty office" };
        })(),
      },
      action("note", "Morning briefing: 14 new emails, 3 need a reply, 1 bill due Thursday", "executed", 300),
      action("note", "Filed 9 newsletters under Later", "executed", 310),
    ],
  };
}

export async function demoAdapter(config: InternalAxiosRequestConfig): Promise<AxiosResponse> {
  const method = (config.method ?? "get").toLowerCase();
  const path = (config.url ?? "").split("?")[0];
  const params = Object.fromEntries(
    Object.entries((config.params ?? {}) as Record<string, unknown>)
      .filter(([, v]) => v !== undefined && v !== null)
      .map(([k, v]) => [k, String(v)])
  );
  const body: Body = typeof config.data === "string" && config.data ? JSON.parse(config.data) : (config.data ?? {});

  // A short pause so loading states look like the real app, not a flash
  await new Promise((r) => setTimeout(r, 120));
  try {
    const data = route(method, path, params, body);
    if (method !== "get") save();
    return { data, status: 200, statusText: "OK", headers: {}, config };
  } catch (err) {
    const status = err instanceof HttpError ? err.status : 500;
    const detail = err instanceof HttpError ? err.detail : "Something went wrong in the demo.";
    const response = { data: { detail }, status, statusText: "Error", headers: {}, config } as AxiosResponse;
    throw new AxiosError(detail, String(status), config, null, response);
  }
}
