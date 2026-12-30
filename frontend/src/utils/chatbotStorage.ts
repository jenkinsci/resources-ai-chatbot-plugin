import { type ChatSession, isChatSession } from "../model/ChatSession";

const REMEMBERED_CHATS_KEY = "chatbot-remembered-chats";

/** Each remembered chat is fetched when the chats are restored. */
export const MAX_REMEMBERED_CHATS = 20;

/**
 * What is kept of a chat after the tab is closed. The messages are not stored
 * in the browser, they are loaded from the backend.
 */
export type RememberedChat = Pick<ChatSession, "id" | "createdAt">;

/**
 * Loads the chats to restore in a new tab from localStorage, newest first.
 *
 * @returns {RememberedChat[]} The remembered chats, or an empty array if there are none or the data is invalid.
 */
export const loadRememberedChats = (): RememberedChat[] => {
  try {
    const parsed = JSON.parse(
      localStorage.getItem(REMEMBERED_CHATS_KEY) ?? "[]",
    );
    return Array.isArray(parsed)
      ? parsed.filter(
          (chat) =>
            typeof chat?.id === "string" && typeof chat.createdAt === "string",
        )
      : [];
  } catch (e) {
    console.error("Failed to load the remembered chats", e);
    return [];
  }
};

const saveRememberedChats = (chats: RememberedChat[]) => {
  try {
    localStorage.setItem(REMEMBERED_CHATS_KEY, JSON.stringify(chats));
  } catch (e) {
    console.error("Failed to save the remembered chats", e);
  }
};

/**
 * Remembers a chat, so that it can be restored after the tab is closed.
 * Only the most recent chats are kept.
 */
export const rememberChat = ({ id, createdAt }: RememberedChat) =>
  saveRememberedChats(
    [
      { id, createdAt },
      ...loadRememberedChats().filter((chat) => chat.id !== id),
    ].slice(0, MAX_REMEMBERED_CHATS),
  );

/**
 * Forgets a chat that was deleted or that the backend no longer has.
 */
export const forgetChat = (id: string) =>
  saveRememberedChats(loadRememberedChats().filter((chat) => chat.id !== id));

/**
 * Loads the saved chatbot sessions from sessionStorage.
 *
 * This function attempts to retrieve and parse the serialized chat sessions
 * stored under the 'chatbot-sessions' key in sessionStorage.
 * If the data is invalid, not present, or contains invalid session objects, it returns an empty array.
 * Image preview links are dropped, because they only work in the page that created them.
 * The loading state is only kept for sessions with a pending request, whose reply can still be recovered.
 *
 * @returns {ChatSession[]} An array of chat sessions, or an empty array if none are found or parsing fails.
 */
export const loadChatbotSessions = (): ChatSession[] => {
  const saved = sessionStorage.getItem("chatbot-sessions");
  if (saved && saved.length > 0) {
    try {
      const parsed = JSON.parse(saved, (key, value) =>
        key === "previewUrl" ? undefined : value,
      );

      if (Array.isArray(parsed) && parsed.every(isChatSession)) {
        return parsed.map((session) =>
          session.isLoading && session.pendingRequest
            ? session
            : { ...session, isLoading: false, loadingStatus: null },
        );
      } else {
        console.error("Invalid chat session data structure:", parsed);
      }
    } catch (e) {
      console.error("Failed to parse saved chat sessions", e);
    }
  }
  return [];
};

/**
 * Retrieves the ID of the last active chatbot session from sessionStorage.
 *
 * This function reads the 'chatbot-last-session-id' value and validates that it
 * corresponds to an existing session. If it's valid, the ID is returned.
 * If not, it returns the ID of the first available session as a fallback.
 * Returns null if no sessions are stored.
 *
 * @returns {string | null} The last active session ID, the first available session ID, or null if no sessions exist.
 */
export const loadChatbotLastSessionId = (): string | null => {
  const sessions: ChatSession[] = loadChatbotSessions();
  if (sessions && sessions.length > 0) {
    const lastSessionId = sessionStorage.getItem("chatbot-last-session-id");

    if (
      lastSessionId &&
      sessions.find((session) => session.id === lastSessionId)
    ) {
      return lastSessionId;
    }
    console.warn(
      "No last session id found: setting the current session to the first item.",
    );
    return sessions[0].id;
  }

  return null;
};
