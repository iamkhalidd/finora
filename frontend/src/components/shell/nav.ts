interface NavItem {
  label: string;
  icon: string;
  href: string;
  match: string[];
  badge?: "imports";
  /** The phone bar has room for five; there these are reached from Overview */
  desktopOnly?: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { label: "Overview", icon: "home", href: "/dashboard", match: ["/dashboard"] },
  { label: "Insights", icon: "insights", href: "/insights", match: ["/insights"], desktopOnly: true },
  // Imports are reviewed as part of the transaction flow, so their badge lives here
  { label: "Transactions", icon: "receipt_long", href: "/transactions", match: ["/transactions", "/imports"], badge: "imports" },
  { label: "Budgets", icon: "pie_chart", href: "/budgets", match: ["/budgets"] },
  { label: "Goals", icon: "savings", href: "/goals", match: ["/goals"], desktopOnly: true },
  { label: "Trading", icon: "candlestick_chart", href: "/trades", match: ["/trades"] },
  { label: "Assistant", icon: "assistant", href: "/assistant", match: ["/assistant"] },
];

export const PHONE_ITEMS = NAV_ITEMS.filter((i) => !i.desktopOnly).map((i) =>
  i.href === "/dashboard" ? { ...i, match: [...i.match, "/insights", "/goals"] } : i
);

export function isActive(pathname: string, match: string[]) {
  return match.some((m) => pathname === m || pathname.startsWith(m + "/"));
}

/** The one "add" action, which follows the section you are in. */
export function quickAdd(pathname: string) {
  return isActive(pathname, ["/trades"])
    ? { href: "/trades/new", label: "Log a trade" }
    : { href: "/transactions/new", label: "Add transaction" };
}
