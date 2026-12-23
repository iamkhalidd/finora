import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { todayInput } from "@/lib/format";
import type { Goal } from "@/lib/types";

export interface GoalPayload {
  name: string;
  target: number;
  deadline: string | null;
}

export function useGoals() {
  return useQuery({
    queryKey: ["goals"],
    queryFn: async () => (await api.get<Goal[]>("/goals/")).data,
  });
}

export function useGoalMutations() {
  const queryClient = useQueryClient();
  const onSuccess = () => queryClient.invalidateQueries({ queryKey: ["goals"] });

  const create = useMutation({
    mutationFn: async (payload: GoalPayload) => (await api.post<Goal>("/goals/", payload)).data,
    onSuccess,
  });
  const update = useMutation({
    mutationFn: async ({ id, ...payload }: GoalPayload & { id: number }) => (await api.put<Goal>(`/goals/${id}`, payload)).data,
    onSuccess,
  });
  const addEntry = useMutation({
    mutationFn: async ({ id, amount }: { id: number; amount: number }) =>
      (await api.post<Goal>(`/goals/${id}/entries`, { amount, date: todayInput() })).data,
    onSuccess,
  });
  const removeEntry = useMutation({
    mutationFn: async ({ id, entryId }: { id: number; entryId: number }) =>
      (await api.delete<Goal>(`/goals/${id}/entries/${entryId}`)).data,
    onSuccess,
  });
  const remove = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/goals/${id}`)).data,
    onSuccess,
  });

  return { create, update, addEntry, removeEntry, remove };
}
