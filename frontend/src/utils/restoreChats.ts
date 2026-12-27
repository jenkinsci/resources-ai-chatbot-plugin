import { v4 as uuidv4 } from "uuid";
import { createBotMessage, fetchSessionHistory } from "../api/chatbot";
import { getChatbotText } from "../data/chatbotTexts";
import { type ChatSession } from "../model/ChatSession";
import { type Message } from "../model/Message";
import { HISTORY_ERROR, type SessionHistory } from "../model/SessionHistory";
import {
  forgetChat,
  loadRememberedChats,
  type RememberedChat,
} from "./chatbotStorage";

/**
 * Converts the messages stored by the backend to chat messages.
 */
export const toChatMessages = (
  history: SessionHistory["messages"],
): Message[] =>
  history.map(({ role, content }) =>
    role === "ai"
      ? createBotMessage(content)
      : { id: uuidv4(), sender: "user", text: content },
  );

const restoreChat = async ({
  id,
  createdAt,
}: RememberedChat): Promise<ChatSession | null> => {
  const history = await fetchSessionHistory(id, new AbortController().signal);

  if (history === HISTORY_ERROR.NOT_FOUND) {
    forgetChat(id);
    return null;
  }
  if (history === HISTORY_ERROR.UNAVAILABLE) {
    return null;
  }
  return {
    id,
    createdAt,
    messages: toChatMessages(history.messages),
    isLoading: history.generating,
    loadingStatus: history.generating
      ? getChatbotText("generatingMessage")
      : null,
  };
};

/**
 * Restores the remembered chats from the backend. Chats that the backend no
 * longer has are forgotten. If it cannot be reached, they stay remembered.
 *
 * @returns The restored chats, newest first
 */
export const restoreChats = async (): Promise<ChatSession[]> => {
  const chats = await Promise.all(loadRememberedChats().map(restoreChat));
  return chats.filter((chat) => chat !== null);
};
