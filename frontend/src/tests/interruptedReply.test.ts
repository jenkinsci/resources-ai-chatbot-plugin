import * as chatbotApi from "../api/chatbot";
import { type ChatSession } from "../model/ChatSession";
import { HISTORY_ERROR } from "../model/SessionHistory";
import {
  HISTORY_POLL_INTERVAL_MS,
  waitForInterruptedReply,
} from "../utils/interruptedReply";

jest.mock("../api/chatbot", () => ({
  createBotMessage: (text: string) => ({
    id: "bot-id",
    sender: "jenkins-bot",
    text,
  }),
  fetchSessionHistory: jest.fn(),
}));

const fetchSessionHistory = chatbotApi.fetchSessionHistory as jest.Mock;

const session: ChatSession = {
  id: "session-1",
  messages: [{ id: "user-1", sender: "user", text: "Hello" }],
  createdAt: "2024-01-01T00:00:00Z",
  isLoading: true,
  loadingStatus: "Generating...",
  pendingRequest: "Hello",
};

const history = (...contents: string[]) => ({
  generating: false,
  messages: contents.map((content, index) => ({
    role: index % 2 === 0 ? "human" : "ai",
    content,
  })),
});

const recover = (restored = session) =>
  waitForInterruptedReply(restored, new AbortController().signal);

describe("waitForInterruptedReply", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    fetchSessionHistory.mockReset();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("keeps checking until the reply is completed", async () => {
    fetchSessionHistory
      .mockResolvedValueOnce({ generating: true, messages: [] })
      .mockResolvedValueOnce(HISTORY_ERROR.UNAVAILABLE)
      .mockResolvedValueOnce(history("Hello", "Hi there"));

    const reply = recover();
    await jest.advanceTimersByTimeAsync(2 * HISTORY_POLL_INTERVAL_MS);

    await expect(reply).resolves.toMatchObject({ text: "Hi there" });
    expect(fetchSessionHistory).toHaveBeenCalledTimes(3);
  });

  it("finds the reply to a message with attached files", async () => {
    fetchSessionHistory.mockResolvedValue(
      history("Hello\n[Attached files: build.log]", "I read the log"),
    );

    await expect(recover()).resolves.toMatchObject({ text: "I read the log" });
  });

  it.each([
    ["the session no longer exists", HISTORY_ERROR.NOT_FOUND],
    ["the generation failed", history()],
    ["only another question was answered", history("Other", "Other reply")],
  ])("returns null when %s", async (_case, result) => {
    fetchSessionHistory.mockResolvedValue(result);

    await expect(recover()).resolves.toBeNull();
  });

  describe("when the same question was already answered", () => {
    const repeated: ChatSession = {
      ...session,
      messages: [
        ...session.messages,
        { id: "bot-1", sender: "jenkins-bot", text: "Hi there" },
        { id: "user-2", sender: "user", text: "Hello" },
      ],
    };

    it("does not repeat the old reply if the new one failed", async () => {
      fetchSessionHistory.mockResolvedValue(history("Hello", "Hi there"));

      await expect(recover(repeated)).resolves.toBeNull();
    });

    it("returns the new reply even if its text is the same", async () => {
      fetchSessionHistory.mockResolvedValue(
        history("Hello", "Hi there", "Hello", "Hi there"),
      );

      await expect(recover(repeated)).resolves.toMatchObject({
        text: "Hi there",
      });
    });
  });

  it("stops checking when it is aborted", async () => {
    fetchSessionHistory.mockResolvedValue({ generating: true, messages: [] });
    const controller = new AbortController();

    const reply = waitForInterruptedReply(session, controller.signal);
    await jest.advanceTimersByTimeAsync(0);
    controller.abort();
    await jest.advanceTimersByTimeAsync(HISTORY_POLL_INTERVAL_MS);

    await expect(reply).resolves.toBeNull();
    expect(fetchSessionHistory).toHaveBeenCalledTimes(1);
  });

  it("gives up after the generation timeout", async () => {
    fetchSessionHistory.mockResolvedValue({ generating: true, messages: [] });

    const reply = recover();
    await jest.advanceTimersByTimeAsync(301_000);

    await expect(reply).resolves.toBeNull();
  });
});
