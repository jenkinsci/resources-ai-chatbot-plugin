import {
  act,
  render,
  screen,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { Chatbot } from "../components/Chatbot";
import * as chatbotApi from "../api/chatbot";
import { HISTORY_ERROR } from "../model/SessionHistory";
import { getChatbotText } from "../data/chatbotTexts";
import * as contextObserver from "../utils/useContextObserver";
import type { SidebarProps } from "../components/Sidebar";
import type { HeaderProps } from "../components/Header";
import type { InputProps } from "../components/Input";
import type { MessagesProps } from "../components/Messages";

jest.mock("../api/chatbot", () => ({
  fetchChatbotReply: jest.fn().mockResolvedValue({
    id: "bot-msg-1",
    sender: "jenkins-bot",
    text: "Bot reply",
  }),
  fetchChatbotReplyWithFiles: jest.fn().mockResolvedValue({
    id: "bot-msg-1",
    sender: "jenkins-bot",
    text: "Bot reply with files",
  }),
  fetchLogPreview: jest.fn().mockResolvedValue("sanitized build log"),
  createChatSession: jest.fn().mockResolvedValue("new-session-id"),
  deleteChatSession: jest.fn().mockResolvedValue(undefined),
  fetchSupportedExtensions: jest.fn().mockResolvedValue(null),
  checkBackendHealth: jest.fn().mockResolvedValue(false),
  fetchProviders: jest.fn().mockResolvedValue([]),
  fetchSessionHistory: jest.fn(),
  createBotMessage: (text: string) => ({
    id: "recovered-msg",
    sender: "jenkins-bot",
    text,
  }),
  validateFile: jest.fn().mockReturnValue({ isValid: true }),
  fileToAttachment: jest.fn().mockReturnValue({
    filename: "test.txt",
    type: "text",
    size: 100,
    mimeType: "text/plain",
  }),
}));

jest.mock("../utils/useContextObserver", () => ({
  useContextObserver: jest.fn(),
}));

jest.mock("uuid", () => ({
  v4: () => "user-msg-id",
}));

jest.mock("../components/Sidebar", () => ({
  Sidebar: ({
    onClose,
    onCreateChat,
    onSwitchChat,
    openConfirmDeleteChatPopup,
    chatList,
  }: SidebarProps) => (
    <div data-testid="sidebar">
      <button onClick={onClose}>Close Sidebar</button>
      <button onClick={onCreateChat}>New Chat</button>
      <button onClick={() => onSwitchChat("session-1")}>Switch Chat</button>
      <button onClick={() => openConfirmDeleteChatPopup("session-1")}>
        Delete Chat
      </button>
      {chatList.map((chat) => (
        <button
          key={chat.id}
          onClick={() => openConfirmDeleteChatPopup(chat.id)}
        >
          {`Delete ${chat.id}`}
        </button>
      ))}
      {chatList.map((chat) => (
        <button key={chat.id} onClick={() => onSwitchChat(chat.id)}>
          {`Open ${chat.id}`}
        </button>
      ))}
    </div>
  ),
}));

jest.mock("../components/Header", () => ({
  Header: ({ openSideBar, clearMessages, providers = [] }: HeaderProps) => (
    <div data-testid="header">
      <button onClick={openSideBar}>Open Sidebar</button>
      <button onClick={() => clearMessages("session-1")}>Clear Chat</button>
      {providers.map((provider) => (
        <span key={provider.id}>{provider.label}</span>
      ))}
    </div>
  ),
}));

jest.mock("../components/Input", () => ({
  Input: ({
    input,
    setInput,
    onSend,
    onCancel,
    onFilesAttached,
    showBuildFailureAction,
    onAnalyzeBuild,
  }: InputProps) => (
    <div data-testid="input">
      {showBuildFailureAction && onAnalyzeBuild && (
        <button onClick={onAnalyzeBuild}>Analyze build failure</button>
      )}
      <textarea
        aria-label="chat-input"
        value={input}
        onChange={(event) => setInput(event.target.value)}
      />
      <button onClick={() => setInput("Hello bot")}>Set Input</button>
      <button onClick={onSend}>Send Message</button>
      <button onClick={onCancel}>Cancel Message</button>
      <button
        onClick={() => onFilesAttached?.([new File(["log"], "build.log")])}
      >
        Attach File
      </button>
    </div>
  ),
}));

jest.mock("../components/Messages", () => ({
  Messages: ({ messages, loadingStatus }: MessagesProps) => (
    <div data-testid="messages">
      {loadingStatus ? "Loading..." : messages.map((m) => m.text).join(",")}
    </div>
  ),
}));

describe("Chatbot component", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    sessionStorage.clear();
    localStorage.clear();
    (contextObserver.useContextObserver as jest.Mock).mockReturnValue({
      buildFailed: false,
      buildContext: null,
      showToast: false,
      setShowToast: jest.fn(),
    });
  });

  it("renders toggle button", () => {
    render(<Chatbot />);
    expect(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    ).toBeInTheDocument();
  });

  it("shows welcome page when no sessions exist", () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    expect(
      screen.getByText(getChatbotText("welcomeMessage")),
    ).toBeInTheDocument();
  });

  it("loads providers into the header", async () => {
    (chatbotApi.fetchProviders as jest.Mock).mockResolvedValueOnce([
      {
        id: "local",
        label: "Local Mistral Model",
        model: "llama.cpp",
        configured: true,
      },
      {
        id: "groq",
        label: "Groq API",
        model: "groq/openai/gpt-oss-20b",
        configured: true,
      },
    ]);

    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    await waitFor(() => {
      expect(screen.getByText("Groq API")).toBeInTheDocument();
    });
  });

  it("creates a new chat when clicking create button", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("createNewChat") }),
    );

    await waitFor(() =>
      expect(screen.getByTestId("messages")).toBeInTheDocument(),
    );
  });

  it("opens sidebar and switches chat", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    fireEvent.click(screen.getByText("Open Sidebar"));
    expect(screen.getByTestId("sidebar")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Switch Chat"));
    expect(screen.getByTestId("messages")).toBeInTheDocument();
  });

  it("creates new chat from sidebar", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByText("Open Sidebar"));
    fireEvent.click(screen.getByText("New Chat"));

    await waitFor(() =>
      expect(screen.getByTestId("messages")).toBeInTheDocument(),
    );
  });

  it("deletes a chat", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByText("Open Sidebar"));
    fireEvent.click(screen.getByText("Delete Chat"));

    expect(screen.getByText(getChatbotText("popupTitle"))).toBeInTheDocument();

    fireEvent.click(screen.getByText(getChatbotText("popupDeleteButton")));

    await waitFor(() =>
      expect(chatbotApi.deleteChatSession).toHaveBeenCalledWith("session-1"),
    );
  });

  it("sends a message and shows bot reply", async () => {
    sessionStorage.setItem(
      "chatbot-sessions",
      JSON.stringify([
        {
          id: "session-1",
          messages: [],
          createdAt: "2024-01-01",
          isLoading: false,
          loadingStatus: null,
        },
      ]),
    );
    sessionStorage.setItem("chatbot-last-session-id", "session-1");

    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    fireEvent.click(screen.getByText("Set Input"));
    fireEvent.click(screen.getByText("Send Message"));

    await waitFor(() => {
      expect(chatbotApi.fetchChatbotReply).toHaveBeenCalledWith(
        "session-1",
        "Hello bot",
        expect.anything(),
      );
    });
  });

  it.each([
    ["a text message", false],
    ["a message with a file", true],
  ])(
    "does not add a bot reply when %s is cancelled",
    async (_name, hasFile) => {
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify([
          {
            id: "session-1",
            messages: [],
            createdAt: "2024-01-01",
            isLoading: false,
            loadingStatus: null,
          },
        ]),
      );
      sessionStorage.setItem("chatbot-last-session-id", "session-1");

      const sendRequest = (
        hasFile
          ? chatbotApi.fetchChatbotReplyWithFiles
          : chatbotApi.fetchChatbotReply
      ) as jest.Mock;
      // Like the real helpers, resolve with the error message on abort.
      sendRequest.mockImplementationOnce((...args) => {
        const signal: AbortSignal = args[hasFile ? 3 : 2];
        return new Promise((resolve) => {
          signal.addEventListener("abort", () =>
            resolve({
              id: "bot-msg-1",
              sender: "jenkins-bot",
              text: getChatbotText("errorMessage"),
            }),
          );
        });
      });

      render(<Chatbot />);
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      );
      if (hasFile) {
        fireEvent.click(screen.getByText("Attach File"));
      }
      fireEvent.click(screen.getByText("Set Input"));
      fireEvent.click(screen.getByText("Send Message"));
      expect(screen.getByTestId("messages")).toHaveTextContent("Loading...");
      expect(sendRequest).toHaveBeenCalledTimes(1);

      await act(async () => {
        fireEvent.click(screen.getByText("Cancel Message"));
      });

      expect(screen.getByTestId("messages").textContent).toBe("Hello bot");
    },
  );

  it("does not send deleted build logs from pending context", async () => {
    jest.useFakeTimers();
    sessionStorage.setItem(
      "chatbot-sessions",
      JSON.stringify([
        {
          id: "session-1",
          messages: [],
          createdAt: "2024-01-01",
          isLoading: false,
          loadingStatus: null,
        },
      ]),
    );
    sessionStorage.setItem("chatbot-last-session-id", "session-1");
    (contextObserver.useContextObserver as jest.Mock).mockReturnValue({
      buildFailed: true,
      buildContext: {
        buildNumber: 42,
        displayName: "example #42",
      },
      showToast: false,
      setShowToast: jest.fn(),
    });
    const consoleOutput = document.createElement("pre");
    consoleOutput.className = "console-output";
    consoleOutput.textContent = "raw Jenkins failure log";
    document.body.appendChild(consoleOutput);

    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    await act(async () => {
      jest.advanceTimersByTime(2000);
    });
    jest.useRealTimers();
    fireEvent.click(
      screen.getByRole("button", {
        name: getChatbotText("analyzeCurrentBuild"),
      }),
    );

    const input = await screen.findByRole("textbox", { name: "chat-input" });
    await waitFor(() =>
      expect(input).toHaveValue(
        "Analyze this Jenkins Build Failure.\n\nsanitized build log",
      ),
    );

    fireEvent.change(input, {
      target: { value: "Analyze this Jenkins Build Failure." },
    });
    fireEvent.click(screen.getByText("Send Message"));

    await waitFor(() =>
      expect(chatbotApi.fetchChatbotReply).toHaveBeenCalledWith(
        "session-1",
        "Analyze this Jenkins Build Failure.\nBuild #42 (example #42)",
        expect.anything(),
      ),
    );
    expect(chatbotApi.fetchChatbotReplyWithFiles).not.toHaveBeenCalled();
  });

  describe("when the page was reloaded during a reply", () => {
    const openInterruptedChat = () => {
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify([
          {
            id: "session-1",
            messages: [{ id: "user-1", sender: "user", text: "Hello" }],
            createdAt: "2024-01-01",
            isLoading: true,
            loadingStatus: "Generating...",
            pendingRequest: "Hello",
          },
        ]),
      );
      render(<Chatbot />);
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      );
    };

    it("shows the reply once the backend has completed it", async () => {
      let completeReply: (history: unknown) => void = () => {};
      (chatbotApi.fetchSessionHistory as jest.Mock).mockReturnValueOnce(
        new Promise((resolve) => {
          completeReply = resolve;
        }),
      );

      openInterruptedChat();
      expect(screen.getByTestId("messages")).toHaveTextContent("Loading...");

      await act(async () =>
        completeReply({
          generating: false,
          messages: [
            { role: "human", content: "Hello" },
            { role: "ai", content: "Hi there" },
          ],
        }),
      );
      expect(screen.getByTestId("messages")).toHaveTextContent(
        "Hello,Hi there",
      );
    });

    it("stops waiting for the reply when it is cancelled", async () => {
      let signal: AbortSignal | undefined;
      (chatbotApi.fetchSessionHistory as jest.Mock).mockImplementationOnce(
        (_: string, historySignal: AbortSignal) => {
          signal = historySignal;
          return new Promise(() => {});
        },
      );

      openInterruptedChat();
      fireEvent.click(screen.getByText("Cancel Message"));

      expect(signal?.aborted).toBe(true);
      expect(screen.getByTestId("messages")).toHaveTextContent(/^Hello$/);
    });

    it("clears the loading state if the session no longer exists", async () => {
      (chatbotApi.fetchSessionHistory as jest.Mock).mockResolvedValueOnce(
        HISTORY_ERROR.NOT_FOUND,
      );

      openInterruptedChat();

      await waitFor(() =>
        expect(screen.getByTestId("messages")).toHaveTextContent(/^Hello$/),
      );
    });
  });

  describe("when the chatbot is opened in a new tab", () => {
    const openRememberedChat = () => {
      localStorage.setItem(
        "chatbot-remembered-chats",
        JSON.stringify([{ id: "session-1", createdAt: "2024-01-01" }]),
      );
      render(<Chatbot />);
      expect(chatbotApi.fetchSessionHistory).not.toHaveBeenCalled();
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      );
    };
    const history = (generating: boolean, ...contents: string[]) => ({
      generating,
      messages: contents.map((content, index) => ({
        role: index % 2 === 0 ? "human" : "ai",
        content,
      })),
    });

    it("restores the previous chats", async () => {
      (chatbotApi.fetchSessionHistory as jest.Mock).mockResolvedValue(
        history(false, "Hello", "Hi there"),
      );

      openRememberedChat();

      expect(await screen.findByTestId("messages")).toHaveTextContent(
        "Hello,Hi there",
      );
    });

    it("shows a reply that was still being generated", async () => {
      (chatbotApi.fetchSessionHistory as jest.Mock)
        .mockResolvedValueOnce(history(true))
        .mockResolvedValueOnce(history(false, "Hello", "Hi there"));

      openRememberedChat();

      await waitFor(() =>
        expect(screen.getByTestId("messages")).toHaveTextContent(
          "Hello,Hi there",
        ),
      );
    });

    it("restores the previous chats when opened from the failure popup", async () => {
      (contextObserver.useContextObserver as jest.Mock).mockReturnValue({
        buildFailed: true,
        buildContext: { buildNumber: 42, displayName: "example #42" },
        showToast: true,
        setShowToast: jest.fn(),
      });
      (chatbotApi.fetchSessionHistory as jest.Mock).mockResolvedValue(
        history(false, "Hello", "Hi there"),
      );
      localStorage.setItem(
        "chatbot-remembered-chats",
        JSON.stringify([{ id: "session-1", createdAt: "2024-01-01" }]),
      );

      render(<Chatbot />);
      fireEvent.click(screen.getByRole("button", { name: "Analyze" }));

      // The analysis opens in its own, empty chat.
      expect(await screen.findByTestId("messages")).toBeEmptyDOMElement();
      fireEvent.click(screen.getByText("Open Sidebar"));
      expect(screen.getByText("Open new-session-id")).toBeInTheDocument();
      fireEvent.click(await screen.findByText("Open session-1"));
      expect(screen.getByTestId("messages")).toHaveTextContent(
        "Hello,Hi there",
      );
    });

    it("does not restore a deleted chat", async () => {
      (chatbotApi.fetchSessionHistory as jest.Mock).mockResolvedValue(
        history(false, "Hello", "Hi there"),
      );
      openRememberedChat();
      await screen.findByTestId("messages");

      fireEvent.click(screen.getByText("Clear Chat"));
      fireEvent.click(screen.getByText(getChatbotText("popupDeleteButton")));

      expect(
        await screen.findByText(getChatbotText("welcomeMessage")),
      ).toBeInTheDocument();
      expect(localStorage.getItem("chatbot-remembered-chats")).toBe("[]");
    });
  });

  it("persists sessions on unmount", () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    window.dispatchEvent(new Event("beforeunload"));

    expect(sessionStorage.getItem("chatbot-sessions")).toBeDefined();
    expect(sessionStorage.getItem("chatbot-last-session-id")).toBeDefined();
  });

  it("logs error when createChatSession returns empty id", async () => {
    const errorSpy = jest.spyOn(console, "error").mockImplementation(() => {});
    (chatbotApi.createChatSession as jest.Mock).mockResolvedValueOnce("");

    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByText(getChatbotText("createNewChat")));

    await waitFor(() => {
      expect(errorSpy).toHaveBeenCalledWith(
        "Add error showage for a couple of seconds.",
      );
    });

    errorSpy.mockRestore();
  });

  it("closes delete popup and resets sessionIdToDelete when cancel button is clicked", () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    fireEvent.click(screen.getByText("Open Sidebar"));
    fireEvent.click(screen.getByText("Delete Chat"));

    expect(screen.getByText(getChatbotText("popupTitle"))).toBeInTheDocument();

    fireEvent.click(screen.getByText(getChatbotText("popupCancelButton")));
    expect(
      screen.queryByText(getChatbotText("popupTitle")),
    ).not.toBeInTheDocument();
  });

  describe("cancelling while two chats wait for a reply", () => {
    const replies = new Map<string, () => void>();
    const signals = new Map<string, AbortSignal>();

    const openChat = (id: string) => {
      fireEvent.click(screen.getByText("Open Sidebar"));
      fireEvent.click(screen.getByText(`Open ${id}`));
    };

    beforeEach(() => {
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify(
          ["session-1", "session-2"].map((id) => ({
            id,
            messages: [],
            createdAt: "2024-01-01",
            isLoading: false,
            loadingStatus: null,
          })),
        ),
      );
      sessionStorage.setItem("chatbot-last-session-id", "session-1");

      const waitForReply = (
        sessionId: string,
        _: string,
        signal: AbortSignal,
      ) =>
        new Promise((resolve) => {
          const reply = (text: string) =>
            resolve({ id: `${sessionId}-reply`, sender: "jenkins-bot", text });
          signals.set(sessionId, signal);
          replies.set(sessionId, () => reply(`Reply in ${sessionId}`));
          signal.addEventListener("abort", () =>
            reply(getChatbotText("errorMessage")),
          );
        });
      (chatbotApi.fetchChatbotReply as jest.Mock)
        .mockImplementationOnce(waitForReply)
        .mockImplementationOnce(waitForReply);

      render(<Chatbot />);
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      );
      for (const id of ["session-1", "session-2"]) {
        openChat(id);
        fireEvent.click(screen.getByText("Set Input"));
        fireEvent.click(screen.getByText("Send Message"));
      }
    });

    it("only cancels the reply of the open chat", async () => {
      openChat("session-1");
      await act(async () => {
        fireEvent.click(screen.getByText("Cancel Message"));
      });

      expect(signals.get("session-1")?.aborted).toBe(true);
      expect(signals.get("session-2")?.aborted).toBe(false);
      expect(screen.getByTestId("messages").textContent).toBe("Hello bot");

      openChat("session-2");
      expect(screen.getByTestId("messages")).toHaveTextContent("Loading...");
      await act(async () => replies.get("session-2")?.());
      expect(screen.getByTestId("messages").textContent).toBe(
        "Hello bot,Reply in session-2",
      );
    });

    it("can still cancel a chat after another one got its reply", async () => {
      await act(async () => replies.get("session-1")?.());

      await act(async () => {
        fireEvent.click(screen.getByText("Cancel Message"));
      });

      expect(signals.get("session-2")?.aborted).toBe(true);
      expect(screen.getByTestId("messages").textContent).toBe("Hello bot");
    });
  });

  describe("deleting a chat from the sidebar", () => {
    const openChats = (ids: string[], currentId: string) => {
      sessionStorage.setItem(
        "chatbot-sessions",
        JSON.stringify(
          ids.map((id) => ({
            id,
            messages: [{ id: `${id}-msg`, sender: "user", text: `In ${id}` }],
            createdAt: "2024-01-01",
            isLoading: false,
            loadingStatus: null,
          })),
        ),
      );
      sessionStorage.setItem("chatbot-last-session-id", currentId);

      render(<Chatbot />);
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      );
      expect(screen.getByTestId("messages")).toHaveTextContent(
        `In ${currentId}`,
      );
    };

    const deleteChat = async (id: string) => {
      fireEvent.click(screen.getByText("Open Sidebar"));
      fireEvent.click(screen.getByText(`Delete ${id}`));
      await act(async () => {
        fireEvent.click(screen.getByText(getChatbotText("popupDeleteButton")));
      });
      expect(chatbotApi.deleteChatSession).toHaveBeenCalledWith(id);
    };

    // The last session id is only saved when the page unloads.
    const getSavedLastSessionId = () => {
      fireEvent(window, new Event("beforeunload"));
      return sessionStorage.getItem("chatbot-last-session-id");
    };

    it("stays in the current chat when another chat is deleted", async () => {
      openChats(["session-1", "session-2", "session-3"], "session-2");

      await deleteChat("session-3");

      expect(screen.getByTestId("messages")).toHaveTextContent("In session-2");
      expect(getSavedLastSessionId()).toBe("session-2");
    });

    it("opens the first chat left when the current chat is deleted", async () => {
      openChats(["session-1", "session-2", "session-3"], "session-2");

      await deleteChat("session-2");

      expect(screen.getByTestId("messages")).toHaveTextContent("In session-1");
      expect(getSavedLastSessionId()).toBe("session-1");
    });

    it("shows the welcome page when the only chat is deleted", async () => {
      openChats(["session-1"], "session-1");

      await deleteChat("session-1");

      expect(
        screen.getByText(getChatbotText("welcomeMessage")),
      ).toBeInTheDocument();
      expect(screen.queryByTestId("messages")).not.toBeInTheDocument();
      expect(getSavedLastSessionId()).toBe("");
    });
  });

  it("closes the sidebar when onClose is called", () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );

    fireEvent.click(screen.getByText("Open Sidebar"));
    expect(screen.getByTestId("sidebar")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Close Sidebar"));
    expect(screen.queryByTestId("sidebar")).not.toBeInTheDocument();
  });
});
