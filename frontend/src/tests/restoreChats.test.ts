import * as chatbotApi from "../api/chatbot";
import { HISTORY_ERROR } from "../model/SessionHistory";
import { loadRememberedChats, rememberChat } from "../utils/chatbotStorage";
import { restoreChats } from "../utils/restoreChats";

jest.mock("../api/chatbot", () => ({
  createBotMessage: (text: string) => ({
    id: "bot-id",
    sender: "jenkins-bot",
    text,
  }),
  fetchSessionHistory: jest.fn(),
}));

const mockHistories = (histories: Record<string, unknown>) =>
  (chatbotApi.fetchSessionHistory as jest.Mock).mockImplementation(
    async (id: string) => histories[id],
  );

const rememberedIds = () => loadRememberedChats().map(({ id }) => id);

describe("restoreChats", () => {
  beforeEach(() => {
    localStorage.clear();
    rememberChat({ id: "older", createdAt: "2024-01-01T00:00:00Z" });
    rememberChat({ id: "newer", createdAt: "2024-01-02T00:00:00Z" });
  });

  it("restores the messages of each chat, newest first", async () => {
    mockHistories({
      older: {
        generating: false,
        messages: [
          { role: "human", content: "Hello" },
          { role: "ai", content: "Hi there" },
        ],
      },
      newer: { generating: true, messages: [] },
    });

    await expect(restoreChats()).resolves.toEqual([
      {
        id: "newer",
        createdAt: "2024-01-02T00:00:00Z",
        messages: [],
        isLoading: true,
        loadingStatus: "Generating...",
      },
      {
        id: "older",
        createdAt: "2024-01-01T00:00:00Z",
        messages: [
          { id: expect.any(String), sender: "user", text: "Hello" },
          { id: "bot-id", sender: "jenkins-bot", text: "Hi there" },
        ],
        isLoading: false,
        loadingStatus: null,
      },
    ]);
  });

  it("forgets the chats that the backend no longer has", async () => {
    mockHistories({
      older: { generating: false, messages: [] },
      newer: HISTORY_ERROR.NOT_FOUND,
    });

    const restored = await restoreChats();

    expect(restored.map(({ id }) => id)).toEqual(["older"]);
    expect(rememberedIds()).toEqual(["older"]);
  });

  it("keeps the chats remembered if the backend is unavailable", async () => {
    mockHistories({
      older: HISTORY_ERROR.UNAVAILABLE,
      newer: HISTORY_ERROR.UNAVAILABLE,
    });

    await expect(restoreChats()).resolves.toEqual([]);
    expect(rememberedIds()).toEqual(["newer", "older"]);
  });
});
