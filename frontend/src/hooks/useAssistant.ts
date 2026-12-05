import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { AssistantAction, AssistantSettings, AssistantStatus, ConnectedAccount } from "@/lib/types";

export function useAssistantSettings() {
  return useQuery({
    queryKey: ["assistant", "settings"],
    queryFn: async () => (await api.get<AssistantSettings>("/assistant/settings")).data,
  });
}

export function useAssistantStatus() {
  return useQuery({
    queryKey: ["assistant", "status"],
    queryFn: async () => (await api.get<AssistantStatus>("/assistant/status")).data,
    refetchOnWindowFocus: true,
  });
}

export function useAssistantActions() {
  return useQuery({
    queryKey: ["assistant", "actions"],
    queryFn: async () => (await api.get<AssistantAction[]>("/assistant/actions")).data,
    refetchOnWindowFocus: true,
  });
}

export function useConnectedAccounts() {
  return useQuery({
    queryKey: ["assistant", "accounts"],
    queryFn: async () => (await api.get<ConnectedAccount[]>("/assistant/accounts")).data,
  });
}

export function useAssistantMutations() {
  const queryClient = useQueryClient();
  const refreshActions = () => queryClient.invalidateQueries({ queryKey: ["assistant", "actions"] });

  const updateSettings = useMutation({
    mutationFn: async (body: Partial<AssistantSettings>) => (await api.put<AssistantSettings>("/assistant/settings", body)).data,
    onSuccess: (data) => queryClient.setQueryData(["assistant", "settings"], data),
  });
  const approve = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantAction>(`/assistant/actions/${id}/approve`)).data,
    onSuccess: refreshActions,
  });
  const reject = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantAction>(`/assistant/actions/${id}/reject`)).data,
    onSuccess: refreshActions,
  });
  const disconnect = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/assistant/accounts/${id}`)).data,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["assistant", "accounts"] });
      refreshActions();
    },
  });

  return { updateSettings, approve, reject, disconnect };
}
