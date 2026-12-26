import {
  act,
  render,
  screen,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { Chatbot } from "../components/Chatbot";
import * as chatbotApi from "../api/chatbot";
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
  }: SidebarProps) => (
    <div data-testid="sidebar">
      <button onClick={onClose}>Close Sidebar</button>
      <button onClick={onCreateChat}>New Chat</button>
      <button onClick={() => onSwitchChat("session-1")}>Switch Chat</button>
      <button onClick={() => openConfirmDeleteChatPopup("session-1")}>
        Delete Chat
      </button>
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
        model: "groq/llama-3.1-8b-instant",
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

    it("clears the loading state if the session no longer exists", async () => {
      (chatbotApi.fetchSessionHistory as jest.Mock).mockResolvedValueOnce(
        "not-found",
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
