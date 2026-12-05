"use client";

import { useParams } from "next/navigation";
import ChatView from "@/components/assistant/ChatView";

export default function ChatPage() {
  const { id } = useParams<{ id: string }>();
  return <ChatView key={id} chatId={Number(id)} />;
}
