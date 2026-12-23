import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { refreshMoney } from "@/hooks/refreshMoney";
import type {
  AssistantAction, AssistantEmail, CalendarDays, AssistantSettings, AssistantStatus, Briefing, Chat, ChatSummary, ConnectedAccount,
  FollowUp, MoneyItem, MoneyOverview, Task,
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

export function useTasks() {
  return useQuery({
    queryKey: ["assistant", "tasks"],
    queryFn: async () => (await api.get<Task[]>("/assistant/tasks")).data,
    refetchOnWindowFocus: true,
  });
}

export function useCalendarDays() {
  return useQuery({
    queryKey: ["assistant", "calendar"],
    queryFn: async () => (await api.get<CalendarDays>("/assistant/calendar")).data,
    refetchOnWindowFocus: true,
  });
}

export function useMoneyFromEmail() {
  return useQuery({
    queryKey: ["assistant", "money"],
    queryFn: async () => (await api.get<MoneyOverview>("/assistant/money")).data,
  });
}

export function useBriefing() {
  return useQuery({
    queryKey: ["assistant", "briefing"],
    queryFn: async () => (await api.get<Briefing | null>("/assistant/briefing")).data,
  });
}

// The assistant may look things up and write a draft before it answers
const AI_TIMEOUT = 120000;

export function useChats() {
  return useQuery({
    queryKey: ["assistant", "chats"],
    queryFn: async () => (await api.get<ChatSummary[]>("/assistant/chats")).data,
  });
}

export function useChat(id: number | null) {
  return useQuery({
    queryKey: ["assistant", "chat", id],
    queryFn: async () => (await api.get<Chat>(`/assistant/chats/${id}`)).data,
    enabled: id !== null,
  });
}

export function useChatMutations() {
  const queryClient = useQueryClient();
  const saved = (chat: Chat) => {
    queryClient.setQueryData(["assistant", "chat", chat.id], chat);
    queryClient.invalidateQueries({ queryKey: ["assistant", "chats"] });
    queryClient.invalidateQueries({ queryKey: ["assistant", "actions"] });
    queryClient.invalidateQueries({ queryKey: ["assistant", "tasks"] }); // add_task in the chat
  };
  const start = useMutation({
    mutationFn: async (content: string) => (await api.post<Chat>("/assistant/chats", { content }, { timeout: AI_TIMEOUT })).data,
    onSuccess: saved,
  });
  const send = useMutation({
    mutationFn: async ({ id, content }: { id: number; content: string }) =>
      (await api.post<Chat>(`/assistant/chats/${id}/messages`, { content }, { timeout: AI_TIMEOUT })).data,
    onSuccess: saved,
  });
  const remove = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/assistant/chats/${id}`)).data,
    onSuccess: (_d, id) => {
      queryClient.removeQueries({ queryKey: ["assistant", "chat", id] });
      queryClient.invalidateQueries({ queryKey: ["assistant", "chats"] });
    },
  });
  return { start, send, remove };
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
    onSuccess: () => refresh("actions", "inbox", "follow-ups", "chat", "calendar"),
  });
  const reject = useMutation({
    mutationFn: async (id: number) => (await api.post<AssistantAction>(`/assistant/actions/${id}/reject`)).data,
    onSuccess: () => refresh("actions", "chat"),
  });
  const editDraft = useMutation({
    mutationFn: async ({ id, body }: { id: number; body: string }) =>
      (await api.patch<AssistantAction>(`/assistant/actions/${id}`, { body })).data,
    onSuccess: () => refresh("actions"),
  });
  const draft = useMutation({
    mutationFn: async ({ id, instructions }: { id: number; instructions?: string }) =>
      (await api.post<AssistantAction>(`/assistant/inbox/${id}/draft`, { instructions: instructions || null }, { timeout: AI_TIMEOUT })).data,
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
      (await api.post<{ queued: boolean; new: number; triaged: number; receipts_matched?: number; error: string | null }>(`/assistant/accounts/${id}/sync`)).data,
    onSuccess: () => {
      refresh("accounts", "inbox", "follow-ups", "actions", "money", "tasks");
      refreshMoney(queryClient);
    },
  });
  const disconnect = useMutation({
    mutationFn: async (id: number) => (await api.delete(`/assistant/accounts/${id}`)).data,
    onSuccess: () => refresh("accounts", "inbox", "follow-ups", "actions"),
  });
  const makeBriefing = useMutation({
    mutationFn: async () => (await api.post<Briefing>("/assistant/briefing", {}, { timeout: AI_TIMEOUT })).data,
    onSuccess: (data) => {
      queryClient.setQueryData(["assistant", "briefing"], data);
      refresh("actions");
    },
  });

  const dismissMoney = useMutation({
    mutationFn: async (id: number) => (await api.post<MoneyItem>(`/assistant/money/${id}/dismiss`)).data,
    onSuccess: () => {
      refresh("money");
      queryClient.invalidateQueries({ queryKey: ["insights"] }); // bills are set aside there
    },
  });

  const addTask = useMutation({
    mutationFn: async (body: { title: string; due_on?: string | null; remind_time?: string | null }) =>
      (await api.post<Task>("/assistant/tasks", body)).data,
    onSuccess: () => refresh("tasks"),
  });
  const updateTask = useMutation({
    mutationFn: async ({ id, ...body }: { id: number; status?: Task["status"]; title?: string; due_on?: string | null; remind_time?: string | null }) =>
      (await api.patch<Task>(`/assistant/tasks/${id}`, body)).data,
    onSuccess: () => refresh("tasks"),
  });
  const nudge = useMutation({
    mutationFn: async (emailId: number) =>
      (await api.post<AssistantAction>(`/assistant/follow-ups/${emailId}/nudge`, {}, { timeout: AI_TIMEOUT })).data,
    onSuccess: () => refresh("actions"),
  });

  return {
    updateSettings, approve, reject, editDraft, draft, markDone, connectGmail, sync, disconnect, makeBriefing, dismissMoney,
    addTask, updateTask, nudge,
  };
}
