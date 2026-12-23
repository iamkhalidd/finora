import type { QueryClient } from "@tanstack/react-query";

/** Everything worked out from transactions. Call after any change to them. */
export function refreshMoney(queryClient: QueryClient) {
  for (const key of ["transactions", "summary", "budgets", "insights"]) queryClient.invalidateQueries({ queryKey: [key] });
}
