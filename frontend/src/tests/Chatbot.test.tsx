import {
  act,
  render,
  screen,
  fireEvent,
  waitFor,
  within,
} from "@testing-library/react";
import fetchMock from "jest-fetch-mock";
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
  checkBackendHealth: jest.fn().mockResolvedValue({ connected: false }),
  createBotMessage: jest.fn((message: string) => ({
    id: "bot-notice",
    sender: "jenkins-bot",
    text: message,
  })),
  fetchProviders: jest.fn().mockResolvedValue([]),
  fetchSessionHistory: jest.fn(),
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
      {chatList.map((chat) => (
        <button
          key={chat.id}
          onClick={(event) =>
            openConfirmDeleteChatPopup(chat.id, event.currentTarget)
          }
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
  Header: ({
    currentSessionId,
    openSideBar,
    sidebarButtonRef,
    clearMessages,
  }: HeaderProps) => (
    <div data-testid="header">
      <button ref={sidebarButtonRef} onClick={openSideBar}>
        Open Sidebar
      </button>
      {currentSessionId && (
        <button
          onClick={(event) =>
            clearMessages(currentSessionId, event.currentTarget)
          }
        >
          Clear Chat
        </button>
      )}
    </div>
  ),
}));

jest.mock("../components/Input", () => ({
  Input: ({
    input,
    setInput,
    onSend,
    modelPicker,
    attachedFiles = [],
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
      <input
        type="file"
        aria-label="Attach test file"
        onChange={(event) =>
          onFilesAttached?.(Array.from(event.target.files ?? []))
        }
      />
      {attachedFiles.map((file) => (
        <span key={file.name}>{file.name}</span>
      ))}
      {modelPicker}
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

const loadSession = () => {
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
};

const pointer = (target: Element, type: string, clientX: number) => {
  const event = new MouseEvent(type, { bubbles: true, clientX, clientY: 100 });
  fireEvent(target, Object.assign(event, { pointerId: 1 }));
};

describe("Chatbot component", () => {
  beforeAll(() => {
    // jsdom exposes the element but does not implement the dialog methods.
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  });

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

  it("hides the launcher while open and restores it with focus on Escape", async () => {
    render(<Chatbot />);
    const launcher = screen.getByRole("button", {
      name: getChatbotText("toggleButtonLabel"),
    });
    expect(launcher).toHaveAttribute("aria-expanded", "false");

    await act(async () => fireEvent.click(launcher));
    const panel = screen.getByRole("region", {
      name: getChatbotText("title"),
    });
    expect(launcher).toHaveAttribute("aria-expanded", "true");
    expect(launcher).not.toBeVisible();
    expect(panel).toHaveFocus();

    fireEvent.keyDown(panel, { key: "Escape" });
    expect(panel).not.toBeInTheDocument();
    expect(launcher).toHaveAttribute("aria-expanded", "false");
    expect(launcher).toBeVisible();
    expect(launcher).toHaveFocus();
  });

  it("shows the welcome page without setup instructions when offline", async () => {
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    expect(chatbotApi.checkBackendHealth).toHaveBeenCalled();
    expect(
      screen.getByText(getChatbotText("welcomeMessage")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: "chat-input" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Assistant service unavailable")).toBeNull();
    expect(screen.queryByText("make api")).toBeNull();
    expect(screen.queryByRole("link", { name: "View setup guide" })).toBeNull();
  });

  it("loads providers into the composer", async () => {
    loadSession();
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

    const composer = within(screen.getByTestId("input"));
    const picker = await composer.findByRole("button", {
      name: "Select model provider",
    });
    fireEvent.click(picker);
    expect(
      composer.getByRole("option", { name: "Groq API" }),
    ).toBeInTheDocument();
  });

  it("creates a new chat when clicking create button", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Open Sidebar" }));
    fireEvent.click(screen.getByText("New Chat"));

    await waitFor(() =>
      expect(screen.getByTestId("messages")).toBeInTheDocument(),
    );
  });

  it("opens a new chat and sends the selected suggestion", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    expect(screen.getByRole("img", { name: "Jenkins" })).toBeInTheDocument();
    const prompt = getChatbotText("suggestPipelinePrompt");
    fireEvent.click(screen.getByRole("button", { name: prompt }));

    await waitFor(() =>
      expect(chatbotApi.fetchChatbotReply).toHaveBeenCalledWith(
        "new-session-id",
        prompt,
        expect.any(AbortSignal),
      ),
    );
  });

  it("cancels the first suggestion in its newly created chat", async () => {
    let finish!: () => void;
    jest.mocked(chatbotApi.fetchChatbotReply).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve(chatbotApi.createBotMessage("Late reply"));
        }),
    );
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    const prompt = getChatbotText("suggestPipelinePrompt");
    fireEvent.click(screen.getByRole("button", { name: prompt }));
    await waitFor(() =>
      expect(chatbotApi.fetchChatbotReply).toHaveBeenCalled(),
    );
    const signal = jest.mocked(chatbotApi.fetchChatbotReply).mock.calls[0][2];
    expect(screen.getByTestId("messages")).toHaveTextContent("Loading...");
    fireEvent.click(screen.getByText("Cancel Message"));
    expect(signal?.aborted).toBe(true);
    await act(async () => finish());
    expect(screen.getByTestId("messages").textContent).toBe(prompt);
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
    loadSession();
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByText("Open Sidebar"));
    fireEvent.click(screen.getByText("Delete session-1"));

    const dialog = screen.getByRole("dialog", {
      name: getChatbotText("popupTitle"),
    });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(
      within(dialog).getByRole("button", {
        name: getChatbotText("popupCancelButton"),
      }),
    ).toHaveFocus();

    fireEvent.click(screen.getByText(getChatbotText("popupDeleteButton")));

    await waitFor(() =>
      expect(chatbotApi.deleteChatSession).toHaveBeenCalledWith("session-1"),
    );
    await waitFor(() => expect(dialog).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Open Sidebar" })).toHaveFocus();
  });

  it("keeps pasted code in the chat when the local model cannot reply", async () => {
    loadSession();
    jest.mocked(chatbotApi.checkBackendHealth).mockResolvedValueOnce({
      connected: true,
      localModelAvailable: false,
    });
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    const code = "pipeline { agent any; stages {} }";
    fireEvent.change(screen.getByRole("textbox", { name: "chat-input" }), {
      target: { value: code },
    });
    fireEvent.click(screen.getByText("Send Message"));

    expect(screen.getByTestId("messages")).toHaveTextContent(code);
    expect(screen.getByTestId("messages")).toHaveTextContent(
      getChatbotText("localModelUnavailableMessage"),
    );
    expect(chatbotApi.fetchChatbotReply).not.toHaveBeenCalled();
  });

  it("preserves the message and attachments when retrying with another provider", async () => {
    loadSession();
    jest.mocked(chatbotApi.checkBackendHealth).mockResolvedValueOnce({
      connected: true,
      localModelAvailable: false,
    });
    jest.mocked(chatbotApi.fetchProviders).mockResolvedValueOnce([
      { id: "local", label: "Local", model: "llama.cpp", configured: true },
      { id: "groq", label: "Groq API", model: "llama", configured: true },
    ]);
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    const composer = within(screen.getByTestId("input"));
    const input = composer.getByRole("textbox", { name: "chat-input" });
    const file = new File(["output"], "build.log", { type: "text/plain" });
    fireEvent.change(input, { target: { value: "Analyze this output" } });
    fireEvent.change(composer.getByLabelText("Attach test file"), {
      target: { files: [file] },
    });
    fireEvent.click(composer.getByRole("button", { name: "Send Message" }));

    expect(input).toHaveValue("Analyze this output");
    expect(composer.getByText("build.log")).toBeInTheDocument();
    expect(chatbotApi.fetchChatbotReplyWithFiles).not.toHaveBeenCalled();
    expect(screen.getByTestId("messages")).toHaveTextContent(
      getChatbotText("localModelUnavailableMessage"),
    );

    fireEvent.click(
      composer.getByRole("button", { name: "Select model provider" }),
    );
    fireEvent.click(composer.getByRole("option", { name: "Groq API" }));
    await act(async () =>
      fireEvent.click(composer.getByRole("button", { name: "Send Message" })),
    );
    expect(chatbotApi.fetchChatbotReplyWithFiles).toHaveBeenCalledWith(
      "session-1",
      "Analyze this output",
      [file],
      expect.any(AbortSignal),
      "groq",
    );
    expect(composer.queryByText("build.log")).not.toBeInTheDocument();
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

  it("previews the log that Jenkins sends, not only the end of it on the page", async () => {
    fetchMock.mockResponseOnce("", { headers: { "X-Text-Size": "20" } });
    fetchMock.mockResponseOnce("complete Jenkins log");
    (contextObserver.useContextObserver as jest.Mock).mockReturnValue({
      buildFailed: true,
      buildContext: null,
      showToast: true,
      setShowToast: jest.fn(),
    });

    render(<Chatbot />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Analyze" }));
    });

    await waitFor(() =>
      expect(chatbotApi.fetchLogPreview).toHaveBeenCalledWith(
        "complete Jenkins log",
      ),
    );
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

  it("asks to analyze the files when they are sent without a message", async () => {
    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    fireEvent.click(screen.getByText("Attach File"));
    fireEvent.click(screen.getByText("Send Message"));

    await waitFor(() =>
      expect(chatbotApi.fetchChatbotReplyWithFiles).toHaveBeenCalledWith(
        "new-session-id",
        "Please analyze the attached file(s).",
        [expect.objectContaining({ name: "build.log" })],
        expect.anything(),
      ),
    );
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

  it("shows a failed creation attempt and lets the user retry", async () => {
    jest.mocked(chatbotApi.createChatSession).mockResolvedValueOnce("");

    render(<Chatbot />);
    fireEvent.click(
      screen.getByRole("button", { name: getChatbotText("toggleButtonLabel") }),
    );
    const newChat = screen.getByRole("button", {
      name: getChatbotText("suggestPipelinePrompt"),
    });
    fireEvent.click(newChat);

    expect(newChat).toBeDisabled();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn’t start a chat. Try again.",
    );
    expect(newChat).toBeEnabled();

    fireEvent.click(newChat);
    expect(await screen.findByTestId("messages")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("restores focus to the sidebar delete button on Cancel", async () => {
    loadSession();
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );

    fireEvent.click(screen.getByText("Open Sidebar"));
    const trigger = screen.getByRole("button", { name: "Delete session-1" });
    fireEvent.click(trigger);

    const dialog = screen.getByRole("dialog", {
      name: getChatbotText("popupTitle"),
    });
    fireEvent.click(
      within(dialog).getByRole("button", {
        name: getChatbotText("popupCancelButton"),
      }),
    );
    expect(dialog).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(chatbotApi.deleteChatSession).not.toHaveBeenCalled();
  });

  it("dismisses on native Escape and restores focus to the header button", async () => {
    loadSession();
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    const trigger = screen.getByRole("button", { name: "Clear Chat" });
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog");

    const cancel = within(dialog).getByRole("button", {
      name: getChatbotText("popupCancelButton"),
    });
    const confirm = within(dialog).getByRole("button", {
      name: getChatbotText("popupDeleteButton"),
    });
    fireEvent.keyDown(cancel, { key: "Tab" });
    expect(confirm).toHaveFocus();
    fireEvent.keyDown(confirm, { key: "Tab", shiftKey: true });
    expect(cancel).toHaveFocus();

    fireEvent(dialog, new Event("cancel", { cancelable: true }));

    expect(dialog).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(chatbotApi.deleteChatSession).not.toHaveBeenCalled();
  });

  it("dismisses only for a click that starts and ends on the backdrop", async () => {
    loadSession();
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    const trigger = screen.getByRole("button", { name: "Clear Chat" });
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog");
    jest.spyOn(dialog, "getBoundingClientRect").mockReturnValue({
      left: 50,
      top: 50,
      right: 250,
      bottom: 250,
    } as DOMRect);

    pointer(dialog, "pointerdown", 100);
    pointer(dialog, "pointerup", 25);
    fireEvent.click(dialog);
    expect(dialog).toBeInTheDocument();

    pointer(dialog, "pointerdown", 25);
    pointer(dialog, "pointerup", 100);
    fireEvent.click(dialog);
    expect(dialog).toBeInTheDocument();

    pointer(dialog, "pointerdown", 25);
    pointer(dialog, "pointerup", 25);
    fireEvent.click(dialog);
    expect(dialog).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("only submits one delete while the confirmation is pending", async () => {
    loadSession();
    let finish!: () => void;
    jest.mocked(chatbotApi.deleteChatSession).mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
    );
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Clear Chat" }));
    const dialog = screen.getByRole("dialog");
    const confirm = within(dialog).getByRole("button", {
      name: getChatbotText("popupDeleteButton"),
    });

    fireEvent.click(confirm);
    expect(confirm).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(confirm);
    fireEvent(dialog, new Event("cancel", { cancelable: true }));
    expect(chatbotApi.deleteChatSession).toHaveBeenCalledTimes(1);
    expect(dialog).toBeInTheDocument();

    await act(async () => finish());
    expect(dialog).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Sidebar" })).toHaveFocus();
  });

  it("keeps the chat when it could not be deleted", async () => {
    loadSession();
    jest
      .mocked(chatbotApi.deleteChatSession)
      .mockRejectedValueOnce(new Error("Failed to delete the chat session"));
    render(<Chatbot />);
    await act(async () =>
      fireEvent.click(
        screen.getByRole("button", {
          name: getChatbotText("toggleButtonLabel"),
        }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Clear Chat" }));
    const dialog = screen.getByRole("dialog");
    const confirm = within(dialog).getByRole("button", {
      name: getChatbotText("popupDeleteButton"),
    });

    await act(async () => fireEvent.click(confirm));
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Could not delete this chat. Try again.",
    );

    await act(async () => fireEvent.click(confirm));
    expect(dialog).not.toBeInTheDocument();
    expect(chatbotApi.deleteChatSession).toHaveBeenCalledTimes(2);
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

    it("aborts only the deleted chat and keeps the active reply", async () => {
      fireEvent.click(screen.getByText("Open Sidebar"));
      fireEvent.click(screen.getByText("Delete session-1"));
      await act(async () => {
        fireEvent.click(screen.getByText(getChatbotText("popupDeleteButton")));
      });
      expect(signals.get("session-1")?.aborted).toBe(true);
      expect(signals.get("session-2")?.aborted).toBe(false);
      await act(async () => replies.get("session-2")?.());
      expect(screen.getByTestId("messages").textContent).toBe(
        "Hello bot,Reply in session-2",
      );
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
