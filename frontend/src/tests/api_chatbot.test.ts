import {
  createBotMessage,
  createChatSession,
  fetchChatbotReply,
  deleteChatSession,
  fetchChatbotReplyWithFiles,
  requestStreamTicket,
  streamChatbotReply,
  fetchProviders,
} from "../api/chatbot";

import { callChatbotApi } from "../utils/callChatbotApi";
import { getChatbotText } from "../data/chatbotTexts";
import { API_BASE_URL, WS_BASE_URL, CHATBOT_API_TIMEOUTS_MS } from "../config";

jest.mock("uuid", () => ({
  v4: () => "mock-uuid",
}));

jest.mock("../utils/callChatbotApi", () => ({
  callChatbotApi: jest.fn(),
}));

jest.mock("../data/chatbotTexts", () => ({
  getChatbotText: jest.fn().mockReturnValue("Fallback error message"),
}));

// Mock global fetch for file upload tests
globalThis.fetch = jest.fn();

describe("chatbotApi", () => {
  describe("createBotMessage", () => {
    it("creates a bot message with text", () => {
      const message = createBotMessage("Hello world");
      expect(message).toEqual({
        id: "mock-uuid",
        sender: "jenkins-bot",
        text: "Hello world",
      });
    });
  });

  describe("createChatSession", () => {
    it("creates a session and returns the session id", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        session_id: "abc123",
      });

      const result = await createChatSession();

      expect(result).toBe("abc123");

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions",
        { method: "POST" },
        { session_id: "" },
        expect.any(Number),
      );
    });

    it("returns empty result if session_id is missing in response", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({});
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const result = await createChatSession();

      expect(result).toBe("");
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "Failed to create chat session: session_id missing in response",
        {},
      );

      consoleErrorSpy.mockRestore();
    });
  });

  describe("fetchChatbotReply", () => {
    it("returns a bot message when API reply is present", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        reply: "Hello from bot!",
      });

      const result = await fetchChatbotReply("session-xyz", "Hi!");

      expect(result).toEqual({
        id: "mock-uuid",
        sender: "jenkins-bot",
        text: "Hello from bot!",
      });

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-xyz/message",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: "Hi!" }),
        },
        {},
        expect.any(Number),
      );
    });

    it("uses fallback error message when API reply is missing", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({});

      const result = await fetchChatbotReply("session-xyz", "Hi!");

      expect(getChatbotText).toHaveBeenCalledWith("errorMessage");

      expect(result).toEqual({
        id: "mock-uuid",
        sender: "jenkins-bot",
        text: "Fallback error message",
      });
    });

    it("includes the selected hosted provider in the request", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        reply: "Hosted reply",
      });

      await fetchChatbotReply("session-xyz", "Hi!", undefined, "groq");

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-xyz/message",
        expect.objectContaining({
          body: JSON.stringify({ message: "Hi!", provider: "groq" }),
        }),
        {},
        expect.any(Number),
      );
    });
  });

  describe("deleteChatSession", () => {
    it("calls callChatbotApi with DELETE method", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce(undefined);

      await deleteChatSession("session-xyz");

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-xyz",
        { method: "DELETE" },
        undefined,
        expect.any(Number),
      );
    });

    it("does not throw when callChatbotApi returns undefined", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce(undefined);

      await expect(deleteChatSession("session-fail")).resolves.toBeUndefined();

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-fail",
        { method: "DELETE" },
        undefined,
        expect.any(Number),
      );
    });
  });

  describe("fetchProviders", () => {
    it("returns provider metadata from the backend", async () => {
      const providers = [
        {
          id: "groq",
          label: "Groq API",
          model: "groq/llama-3.1-8b-instant",
          configured: true,
        },
      ];
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({ providers });

      await expect(fetchProviders()).resolves.toEqual(providers);
      expect(callChatbotApi).toHaveBeenCalledWith(
        "providers",
        { method: "GET" },
        { providers: [] },
        expect.any(Number),
      );
    });

    it("returns an empty list when the backend request fails", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({ providers: [] });

      await expect(fetchProviders()).resolves.toEqual([]);
    });
  });

  describe("fetchChatbotReplyWithFiles", () => {
    beforeEach(() => {
      jest.clearAllMocks();
      (globalThis.fetch as jest.Mock).mockClear();
      jest.useFakeTimers();
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it("successfully uploads files and returns bot reply", async () => {
      const mockResponse = {
        reply: "File analyzed successfully!",
      };
      (globalThis.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      });

      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();

      const result = await fetchChatbotReplyWithFiles(
        "session-xyz",
        "Analyze this file",
        files,
        controller.signal,
        "groq",
      );

      expect(result).toEqual({
        id: "mock-uuid",
        sender: "jenkins-bot",
        text: "File analyzed successfully!",
      });

      expect(globalThis.fetch).toHaveBeenCalledWith(
        `${API_BASE_URL}/api/chatbot/sessions/session-xyz/message/upload`,
        expect.objectContaining({
          method: "POST",
          signal: expect.any(AbortSignal),
        }),
      );
      const request = (globalThis.fetch as jest.Mock).mock.calls[0][1];
      expect(request.body.get("provider")).toBe("groq");
    });

    it("returns fallback message when API response is not ok", async () => {
      (globalThis.fetch as jest.Mock).mockResolvedValueOnce({
        ok: false,
        status: 500,
        json: async () => ({ detail: "Internal server error" }),
      });

      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const result = await fetchChatbotReplyWithFiles(
        "session-xyz",
        "Hello",
        files,
        controller.signal,
      );

      expect(result.text).toBe("Fallback error message");
      expect(consoleErrorSpy).toHaveBeenCalled();
      consoleErrorSpy.mockRestore();
    });

    it("aborts the request when timeout elapses", async () => {
      // Mock fetch to reject with AbortError when signal is aborted
      (globalThis.fetch as jest.Mock).mockImplementationOnce(
        (_url: string, options?: RequestInit) =>
          new Promise((_, reject) => {
            // Reject with AbortError when signal is aborted
            if (options?.signal) {
              options.signal.addEventListener("abort", () => {
                const error = new DOMException("Aborted", "AbortError");
                reject(error);
              });
            }
          }) as unknown as Promise<Response>,
      );

      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const promise = fetchChatbotReplyWithFiles(
        "session-xyz",
        "Hello",
        files,
        controller.signal,
      );

      // Fast-forward time to trigger timeout
      jest.advanceTimersByTime(CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE);

      // Wait for promise to resolve after timeout
      const result = await promise;

      expect(result.text).toBe("Fallback error message");
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        expect.stringContaining("timed out"),
      );
      consoleErrorSpy.mockRestore();
    });

    it("cancels the request when external signal is aborted", async () => {
      // Mock fetch to reject when signal is aborted
      (globalThis.fetch as jest.Mock).mockImplementationOnce(
        (_url: string, options?: RequestInit) =>
          new Promise((_, reject) => {
            if (options?.signal) {
              options.signal.addEventListener("abort", () => {
                reject(new DOMException("Aborted", "AbortError"));
              });
            }
          }) as unknown as Promise<Response>,
      );

      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const promise = fetchChatbotReplyWithFiles(
        "session-xyz",
        "Hello",
        files,
        controller.signal,
      );

      // Abort the external signal (simulating user clicking Cancel)
      controller.abort();

      const result = await promise;

      expect(result.text).toBe("Fallback error message");
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "API request cancelled by user",
      );
      consoleErrorSpy.mockRestore();
    });

    it("handles already aborted external signal", async () => {
      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();
      controller.abort(); // Abort before calling the function

      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const result = await fetchChatbotReplyWithFiles(
        "session-xyz",
        "Hello",
        files,
        controller.signal,
      );

      expect(result.text).toBe("Fallback error message");
      expect(consoleErrorSpy).toHaveBeenCalled();
      consoleErrorSpy.mockRestore();
    });

    it("handles network errors gracefully", async () => {
      (globalThis.fetch as jest.Mock).mockRejectedValueOnce(
        new Error("Network error"),
      );

      const files = [new File(["content"], "test.txt", { type: "text/plain" })];
      const controller = new AbortController();
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const result = await fetchChatbotReplyWithFiles(
        "session-xyz",
        "Hello",
        files,
        controller.signal,
      );

      expect(result.text).toBe("Fallback error message");
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "API error uploading files:",
        expect.any(Error),
      );
      consoleErrorSpy.mockRestore();
    });

    it("creates FormData with message and files correctly", async () => {
      const mockResponse = {
        reply: "Success",
      };
      (globalThis.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => mockResponse,
      });

      const files = [
        new File(["content1"], "file1.txt", { type: "text/plain" }),
        new File(["content2"], "file2.txt", { type: "text/plain" }),
      ];
      const controller = new AbortController();

      await fetchChatbotReplyWithFiles(
        "session-xyz",
        "Test message",
        files,
        controller.signal,
      );

      const fetchCall = (globalThis.fetch as jest.Mock).mock.calls[0];
      expect(fetchCall[1]?.body).toBeInstanceOf(FormData);
      expect((fetchCall[1]?.body as FormData).get("log_context")).toBeNull();
      expect((fetchCall[1]?.body as FormData).get("files")).toBe(files[0]);
    });
  });

  describe("WebSocket streaming with stream ticket", () => {
    const originalWebSocket = global.WebSocket;

    afterEach(() => {
      global.WebSocket = originalWebSocket;
      jest.clearAllMocks();
    });

    it("requestStreamTicket posts to sessions/{id}/stream-ticket via Gatekeeper", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        ticket: "ticket-123",
        expires_in: 30,
      });

      const ticket = await requestStreamTicket("session-xyz");

      expect(ticket).toBe("ticket-123");
      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-xyz/stream-ticket",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
          signal: undefined,
        },
        null,
        CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
      );
    });

    it("streamChatbotReply connects with ?ticket=... (no user_id) and streams tokens", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        ticket: "one-time-ticket",
        expires_in: 30,
      });

      let capturedUrl = "";
      let sentPayload = "";

      class MockWebSocket {
        static OPEN = 1;
        static CONNECTING = 0;
        static CLOSED = 3;
        readyState = MockWebSocket.OPEN;
        onopen: (() => void) | null = null;
        onmessage: ((event: MessageEvent) => void) | null = null;
        onerror: ((event: Event) => void) | null = null;
        onclose: (() => void) | null = null;

        constructor(url: string) {
          capturedUrl = url;
          queueMicrotask(() => {
            this.onopen?.();
            this.onmessage?.({
              data: JSON.stringify({ token: "Hello " }),
            } as MessageEvent);
            this.onmessage?.({
              data: JSON.stringify({ token: "Jenkins" }),
            } as MessageEvent);
            this.onmessage?.({
              data: JSON.stringify({ end: true }),
            } as MessageEvent);
          });
        }

        send(data: string) {
          sentPayload = data;
        }

        close() {
          this.readyState = MockWebSocket.CLOSED;
        }
      }

      global.WebSocket = MockWebSocket as unknown as typeof WebSocket;

      const tokens: string[] = [];
      const result = await streamChatbotReply(
        "session-xyz",
        "Hi",
        (t) => tokens.push(t),
      );

      expect(capturedUrl).toBe(
        `${WS_BASE_URL}/api/chatbot/sessions/session-xyz/stream?ticket=one-time-ticket`,
      );
      expect(capturedUrl).not.toContain("user_id");
      expect(JSON.parse(sentPayload)).toEqual({ message: "Hi" });
      expect(tokens).toEqual(["Hello ", "Jenkins"]);
      expect(result.text).toBe("Hello Jenkins");
    });

    it("streamChatbotReply returns fallback message if ticket request fails", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce(null);
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();

      const result = await streamChatbotReply("session-xyz", "Hi", jest.fn());

      expect(result.text).toBe("Fallback error message");
      consoleErrorSpy.mockRestore();
    });
  });
});
