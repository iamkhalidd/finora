import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type {
  AssistantAction, AssistantEmail, AssistantSettings, AssistantStatus, Briefing, ConnectedAccount, FollowUp,
} from "@/lib/types";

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

export function useAssistantInbox(view: "needs_reply" | "important" | "all" = "needs_reply") {
  return useQuery({
    queryKey: ["assistant", "inbox", view],
    queryFn: async () => (await api.get<AssistantEmail[]>("/assistant/inbox", { params: { view } })).data,
    refetchOnWindowFocus: true,
  });
}

export function useFollowUps() {
  return useQuery({
    queryKey: ["assistant", "follow-ups"],
    queryFn: async () => (await api.get<FollowUp[]>("/assistant/follow-ups")).data,
  });
}

export function useBriefing() {
  return useQuery({
    queryKey: ["assistant", "briefing"],
    queryFn: async () => (await api.get<Briefing | null>("/assistant/briefing")).data,
  });
}

export function useAssistantMutations() {
  const queryClient = useQueryClient();
  const refresh = (...keys: string[]) => keys.forEach((k) => queryClient.invalidateQueries({ queryKey: ["assistant", k] }));

  const updateSettings = useMutation({
    mutationFn: async (body: Partial<AssistantSettings>) => (await api.put<AssistantSettings>("/assistant/settings", body)).data,
    onSuccess: (data) => queryClient.setQueryData(["assistant", "settings"], data),
  });
  const approve = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantAction>(`/assistant/actions/${id}/approve`)).data,
    onSuccess: () => refresh("actions", "inbox", "follow-ups"),
  });
  const reject = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantAction>(`/assistant/actions/${id}/reject`)).data,
    onSuccess: () => refresh("actions"),
  });
  const editDraft = useMutation({
    mutationFn: async ({ id, body }: { id: number; body: string }) =>
      (await api.patch<AssistantAction>(`/assistant/actions/${id}`, { body })).data,
    onSuccess: () => refresh("actions"),
  });
  const draft = useMutation({
    mutationFn: async ({ id, instructions }: { id: number; instructions?: string }) =>
      (await api.post<AssistantAction>(`/assistant/inbox/${id}/draft`, { instructions: instructions || null })).data,
    onSuccess: () => refresh("actions"),
  });
  const markDone = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantEmail>(`/assistant/inbox/${id}/done`)).data,
    onSuccess: () => refresh("inbox", "follow-ups"),
  });
  const connectGmail = useMutation({
    mutationFn: async () => (await api.get<{ url: string }>("/assistant/google/connect")).data,
    onSuccess: ({ url }) => window.location.assign(url),
  });
  const sync = useMutation({
    mutationFn: async (id: number) =>
      (await api.post<{ queued: boolean; new: number; triaged: number; error: string | null }>(`/assistant/accounts/${id}/sync`)).data,
    onSuccess: () => refresh("accounts", "inbox", "follow-ups", "actions"),
  });
  const disconnect = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/assistant/accounts/${id}`)).data,
    onSuccess: () => refresh("accounts", "inbox", "follow-ups", "actions"),
  });
  const makeBriefing = useMutation({
    mutationFn: async () => (await api.post<Briefing>("/assistant/briefing")).data,
    onSuccess: (data) => {
      queryClient.setQueryData(["assistant", "briefing"], data);
      refresh("actions");
    },
  });

  return { updateSettings, approve, reject, editDraft, draft, markDone, connectGmail, sync, disconnect, makeBriefing };
}
