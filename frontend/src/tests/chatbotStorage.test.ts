import {
  loadChatbotSessions,
  loadChatbotLastSessionId,
  forgetChat,
  loadRememberedChats,
  MAX_REMEMBERED_CHATS,
  rememberChat,
} from "../utils/chatbotStorage";
import { type ChatSession } from "../model/ChatSession";
import { type FileAttachment } from "../model/Message";

describe("storageUtils", () => {
  const mockSessions: ChatSession[] = [
    {
      id: "session-1",
      messages: [],
      createdAt: "2024-01-01T00:00:00Z",
      isLoading: false,
      loadingStatus: null,
    },
    {
      id: "session-2",
      messages: [],
      createdAt: "2024-01-02T00:00:00Z",
      isLoading: false,
      loadingStatus: null,
    },
  ];

  beforeEach(() => {
    sessionStorage.clear();
    jest.clearAllMocks();
  });

  describe("loadChatbotSessions", () => {
    it("returns parsed sessions when data exists and is valid", () => {
      sessionStorage.setItem("chatbot-sessions", JSON.stringify(mockSessions));
      const result = loadChatbotSessions();
      expect(result).toEqual(mockSessions);
    });

    it("clears the loading state of a session saved without its pending request", () => {
      const interruptedSession: ChatSession = {
        id: "session-3",
        messages: [{ id: "message-1", sender: "user", text: "Hello" }],
        createdAt: "2024-01-03T00:00:00Z",
        isLoading: true,
        loadingStatus: "Generating...",
      };
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify([interruptedSession, mockSessions[0]]),
      );

      const result = loadChatbotSessions();

      expect(result).toEqual([
        { ...interruptedSession, isLoading: false, loadingStatus: null },
        mockSessions[0],
      ]);
    });

    it("drops the image preview links, which end with the page", () => {
      const image: FileAttachment = {
        filename: "error.png",
        type: "image",
        size: 100,
        mimeType: "image/png",
      };
      const sessionWithFile = (file: FileAttachment): ChatSession => ({
        ...mockSessions[0],
        messages: [
          { id: "message-1", sender: "user", text: "Hello", files: [file] },
        ],
      });
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify([
          sessionWithFile({ ...image, previewUrl: "blob:http://localhost/1" }),
        ]),
      );

      expect(loadChatbotSessions()).toEqual([sessionWithFile(image)]);
    });

    it("keeps the loading state of a session with a pending request", () => {
      const pendingSession: ChatSession = {
        ...mockSessions[0],
        isLoading: true,
        loadingStatus: "Generating...",
        pendingRequest: "Hello",
      };
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify([pendingSession]),
      );

      expect(loadChatbotSessions()).toEqual([pendingSession]);
    });

    it("returns empty array when no data exists", () => {
      const result = loadChatbotSessions();
      expect(result).toEqual([]);
    });

    it("returns empty array when data is invalid JSON", () => {
      sessionStorage.setItem("chatbot-sessions", "not-json");
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();
      const result = loadChatbotSessions();
      expect(result).toEqual([]);
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "Failed to parse saved chat sessions",
        expect.any(SyntaxError),
      );
    });

    it("returns empty array if the session has an invalid shape", () => {
      const invalidSessions = JSON.stringify([
        {
          id: "bad-session",
          messages: "invalid-object-structure",
          createdAt: "2024-01-01T00:00:00Z",
          isLoading: true,
        },
      ]);

      sessionStorage.setItem("chatbot-sessions", invalidSessions);

      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();
      const result = loadChatbotSessions();

      expect(result).toEqual([]);
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "Invalid chat session data structure:",
        expect.anything(),
      );

      consoleErrorSpy.mockRestore();
    });

    it("returns empty array when saved data is an empty string", () => {
      sessionStorage.setItem("chatbot-sessions", "");
      const result = loadChatbotSessions();
      expect(result).toEqual([]);
    });

    it("returns empty array when saved data is an empty array", () => {
      sessionStorage.setItem("chatbot-sessions", "[]");
      const result = loadChatbotSessions();
      expect(result).toEqual([]);
    });
  });

  describe("remembered chats", () => {
    beforeEach(() => localStorage.clear());

    it("remembers only the id and date of a chat, newest first", () => {
      rememberChat(mockSessions[0]);
      rememberChat({
        ...mockSessions[1],
        messages: [{ id: "message-1", sender: "user", text: "secret" }],
      } as ChatSession);

      expect(loadRememberedChats()).toEqual([
        { id: "session-2", createdAt: mockSessions[1].createdAt },
        { id: "session-1", createdAt: mockSessions[0].createdAt },
      ]);
    });

    it("drops the oldest chats beyond the limit", () => {
      for (let i = 1; i <= MAX_REMEMBERED_CHATS + 2; i++) {
        rememberChat({ id: `chat-${i}`, createdAt: "2024-01-01T00:00:00Z" });
      }

      const ids = loadRememberedChats().map(({ id }) => id);
      expect(ids).toHaveLength(MAX_REMEMBERED_CHATS);
      expect(ids[0]).toBe(`chat-${MAX_REMEMBERED_CHATS + 2}`);
      expect(ids[ids.length - 1]).toBe("chat-3");
    });

    it("remembers a chat only once, as the newest", () => {
      rememberChat(mockSessions[0]);
      rememberChat(mockSessions[1]);
      rememberChat(mockSessions[0]);

      expect(loadRememberedChats().map(({ id }) => id)).toEqual([
        "session-1",
        "session-2",
      ]);
    });

    it("forgets a chat", () => {
      rememberChat(mockSessions[0]);
      rememberChat(mockSessions[1]);
      forgetChat("session-2");

      expect(loadRememberedChats().map(({ id }) => id)).toEqual(["session-1"]);
    });

    it.each(["not-json", "{}", '[null, { "id": 1 }]'])(
      "ignores invalid data: %s",
      (saved) => {
        const consoleErrorSpy = jest
          .spyOn(console, "error")
          .mockImplementation();
        localStorage.setItem("chatbot-remembered-chats", saved);

        expect(loadRememberedChats()).toEqual([]);
        consoleErrorSpy.mockRestore();
      },
    );
  });

  describe("loadChatbotLastSessionId", () => {
    it("returns the last session ID if it exists and matches a session", () => {
      sessionStorage.setItem("chatbot-sessions", JSON.stringify(mockSessions));
      sessionStorage.setItem("chatbot-last-session-id", "session-2");
      const result = loadChatbotLastSessionId();
      expect(result).toBe("session-2");
    });

    it("returns the first session ID if the last session ID does not match", () => {
      const consoleWarnSpy = jest.spyOn(console, "warn").mockImplementation();
      sessionStorage.setItem("chatbot-sessions", JSON.stringify(mockSessions));
      sessionStorage.setItem("chatbot-last-session-id", "non-existent-id");
      const result = loadChatbotLastSessionId();
      expect(consoleWarnSpy).toHaveBeenCalledWith(
        "No last session id found: setting the current session to the first item.",
      );
      expect(result).toBe("session-1");
    });

    it("returns the first session ID if no last session ID is stored", () => {
      const consoleWarnSpy = jest.spyOn(console, "warn").mockImplementation();
      sessionStorage.setItem("chatbot-sessions", JSON.stringify(mockSessions));
      const result = loadChatbotLastSessionId();
      expect(consoleWarnSpy).toHaveBeenCalled();
      expect(result).toBe("session-1");
    });

    it("returns null if no sessions exist", () => {
      const result = loadChatbotLastSessionId();
      expect(result).toBeNull();
    });
  });
});
