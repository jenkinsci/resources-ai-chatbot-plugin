import {
  checkBackendHealth,
  createBotMessage,
  createChatSession,
  fetchChatbotReply,
  deleteChatSession,
  fetchChatbotReplyWithFiles,
  fetchProviders,
  validatePipeline,
  fetchSessionHistory,
} from "../api/chatbot";

import { callChatbotApi } from "../utils/callChatbotApi";
import { HISTORY_ERROR } from "../model/SessionHistory";
import { getChatbotText } from "../data/chatbotTexts";
import { API_BASE_URL, CHATBOT_API_TIMEOUTS_MS } from "../config";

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
  describe("checkBackendHealth", () => {
    it("distinguishes a reachable API from an unloaded local model", async () => {
      (fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => ({ status: "healthy", llm_available: false }),
      });
      await expect(checkBackendHealth()).resolves.toEqual({
        connected: true,
        localModelAvailable: false,
      });
    });

    it("supports a health endpoint without model readiness", async () => {
      (fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        json: async () => ({ status: "healthy" }),
      });
      await expect(checkBackendHealth()).resolves.toEqual({ connected: true });
    });
  });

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

    it.each(["  \n", null, {}])(
      "provides visible feedback for an unusable reply %j",
      async (reply) => {
        (callChatbotApi as jest.Mock).mockResolvedValueOnce({ reply });
        expect((await fetchChatbotReply("session-xyz", "Hi")).text).toBe(
          "Fallback error message",
        );
      },
    );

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

  describe("fetchSessionHistory", () => {
    const fetchHistory = () =>
      fetchSessionHistory("session-xyz", new AbortController().signal);

    it("returns the history of the session", async () => {
      const history = {
        messages: [{ role: "human", content: "Hello" }],
        generating: true,
      };
      (globalThis.fetch as jest.Mock).mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => history,
      });

      await expect(fetchHistory()).resolves.toEqual(history);
      expect(globalThis.fetch).toHaveBeenCalledWith(
        `${API_BASE_URL}/api/chatbot/sessions/session-xyz/message`,
        expect.objectContaining({ method: "GET" }),
      );
    });

    it.each([
      [404, HISTORY_ERROR.NOT_FOUND],
      [500, HISTORY_ERROR.UNAVAILABLE],
    ])("maps HTTP %i to %s", async (status, expected) => {
      (globalThis.fetch as jest.Mock).mockResolvedValueOnce({
        ok: false,
        status,
      });

      await expect(fetchHistory()).resolves.toBe(expected);
    });

    it("returns unavailable when the backend cannot be reached", async () => {
      const consoleErrorSpy = jest.spyOn(console, "error").mockImplementation();
      (globalThis.fetch as jest.Mock).mockRejectedValueOnce(
        new TypeError("Failed to fetch"),
      );

      await expect(fetchHistory()).resolves.toBe(HISTORY_ERROR.UNAVAILABLE);
      consoleErrorSpy.mockRestore();
    });
  });

  describe("deleteChatSession", () => {
    it("calls callChatbotApi with DELETE method", async () => {
      (callChatbotApi as jest.Mock).mockResolvedValueOnce({
        message: "Session session-xyz deleted.",
      });

      await deleteChatSession("session-xyz");

      expect(callChatbotApi).toHaveBeenCalledWith(
        "sessions/session-xyz",
        { method: "DELETE" },
        false,
        expect.any(Number),
        expect.any(Function),
      );
    });

    describe("with the real API helper", () => {
      beforeEach(() => {
        (callChatbotApi as jest.Mock).mockImplementationOnce(
          jest.requireActual("../utils/callChatbotApi").callChatbotApi,
        );
        jest.spyOn(console, "error").mockImplementation(() => {});
      });

      afterEach(() => {
        jest.mocked(console.error).mockRestore();
      });

      it("throws when the backend cannot be reached", async () => {
        (fetch as jest.Mock).mockRejectedValueOnce(
          new TypeError("Failed to fetch"),
        );

        await expect(deleteChatSession("session-fail")).rejects.toThrow();
      });

      it("throws when the backend fails to delete the session", async () => {
        (fetch as jest.Mock).mockResolvedValueOnce({ ok: false, status: 500 });

        await expect(deleteChatSession("session-fail")).rejects.toThrow();
      });

      it("accepts a session that the backend no longer has", async () => {
        (fetch as jest.Mock).mockResolvedValueOnce({ ok: false, status: 404 });

        await expect(deleteChatSession("expired")).resolves.toBeUndefined();
      });
    });
  });

  describe("fetchProviders", () => {
    it("returns provider metadata from the backend", async () => {
      const providers = [
        {
          id: "groq",
          label: "Groq API",
          model: "groq/openai/gpt-oss-20b",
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

  describe("validatePipeline", () => {
    it("calls pipeline/validate endpoint with pipeline content", async () => {
      const mockResult = {
        is_valid: true,
        pipeline_type: "declarative",
        errors: [],
        warnings: [],
        suggestions: [],
        stages: ["Build"],
      };
      (callChatbotApi as jest.Mock).mockResolvedValueOnce(mockResult);

      const result = await validatePipeline("pipeline { agent any stages {} }");

      expect(result).toEqual(mockResult);
      expect(callChatbotApi).toHaveBeenCalledWith(
        "pipeline/validate",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            pipeline_content: "pipeline { agent any stages {} }",
          }),
        },
        null,
        expect.any(Number),
        expect.any(Function),
      );
    });

    it("forwards cancellation and returns a distinct unavailable result", async () => {
      const { signal } = new AbortController();
      (callChatbotApi as jest.Mock).mockResolvedValueOnce(null);
      await expect(validatePipeline("node {}", signal)).resolves.toBeNull();
      expect(callChatbotApi).toHaveBeenCalledWith(
        "pipeline/validate",
        expect.objectContaining({ signal }),
        null,
        expect.any(Number),
        expect.any(Function),
      );
    });

    it("recognizes an oversized pipeline from the field-specific 422 response", async () => {
      jest
        .mocked(callChatbotApi)
        .mockImplementationOnce(
          async (_path, _request, _fallback, _timeout, onHttpError) =>
            onHttpError?.({
              status: 422,
              json: async () => ({
                detail: [
                  {
                    type: "string_too_long",
                    loc: ["body", "pipeline_content"],
                    ctx: { max_length: 100_000 },
                  },
                ],
              }),
            } as Response),
        );
      await expect(validatePipeline("node {}")).resolves.toEqual({
        maxLength: 100_000,
      });
    });
  });
});
