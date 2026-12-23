import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { todayInput } from "@/lib/format";
import type { Insights } from "@/lib/types";

/** The server has no idea what day it is for the user, so it's always told. */
export function useInsights(month: string) {
  const today = todayInput();
  return useQuery({
    queryKey: ["insights", month, today],
    queryFn: async () => (await api.get<Insights>("/insights/", { params: { month, today } })).data,
    placeholderData: keepPreviousData,
  });
}
