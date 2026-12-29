import { useCallback, useState, useEffect, useRef } from "react";

import { type Message } from "../model/Message";
import { type ChatSession } from "../model/ChatSession";
import {
  fetchChatbotReply,
  fetchChatbotReplyWithFiles,
  fetchLogPreview,
  createChatSession,
  deleteChatSession,
  fetchSupportedExtensions,
  checkBackendHealth,
  fetchProviders,
  validateFile,
  fileToAttachment,
  type SupportedExtensions,
  type ProviderMetadata,
} from "../api/chatbot";
import { Header } from "./Header";
import { Messages } from "./Messages";
import { Sidebar } from "./Sidebar";
import { Input } from "./Input";
import { chatbotStyles } from "../styles/styles";
import { getChatbotText } from "../data/chatbotTexts";
import {
  forgetChat,
  loadChatbotSessions,
  loadChatbotLastSessionId,
  rememberChat,
} from "../utils/chatbotStorage";
import {
  waitForCompletedHistory,
  waitForInterruptedReply,
} from "../utils/interruptedReply";
import { restoreChats, toChatMessages } from "../utils/restoreChats";
import { v4 as uuidv4 } from "uuid";
import { ProactiveToast } from "./Toast";
import { useContextObserver } from "../utils/useContextObserver";
import { ArrowUpRight } from "lucide-react";
import {
  ANALYZE_BUILD_INPUT_PREFIX,
  ANALYZE_BUILD_MESSAGE,
  buildDisplayedMessage,
  getConsoleLogContext,
  removeLogContext,
} from "../utils/buildFailureAnalysis";

const BUILD_ANALYSIS_ACTION_DELAY_MS = 2000;

/**
 * Chatbot is the core component responsible for managing the chatbot display.
 */

const BACKEND_HEALTH_POLL_INTERVAL_MS = 5 * 60 * 1000;

export const Chatbot = () => {
  // One controller per chat, since several chats can wait for a reply at once.
  const abortControllersRef = useRef(new Map<string, AbortController>());
  const interruptedRepliesRef = useRef(new Map<string, AbortController>());

  const [isOpen, setIsOpen] = useState(false);
  const [input, setInput] = useState("");
  const [sessions, setSessions] = useState<ChatSession[]>(loadChatbotSessions);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(
    loadChatbotLastSessionId,
  );
  const [isSidebarOpen, setIsSidebarOpen] = useState<boolean>(false);
  const [isPopupOpen, setIsPopupOpen] = useState<boolean>(false);
  const [sessionIdToDelete, setSessionIdToDelete] = useState<string | null>(
    null,
  );
  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);
  const [supportedExtensions, setSupportedExtensions] =
    useState<SupportedExtensions | null>(null);
  const [isBackendConnected, setIsBackendConnected] = useState(false);
  const [lastBackendCheck, setLastBackendCheck] = useState<Date | null>(null);
  const [pendingLogContext, setPendingLogContext] = useState<string | null>(
    null,
  );
  const [showBuildAnalysisAction, setShowBuildAnalysisAction] = useState(false);
  const [analysisActionSuppressed, setAnalysisActionSuppressed] =
    useState(false);
  const [providers, setProviders] = useState<ProviderMetadata[]>([]);
  const [selectedProviderId, setSelectedProviderId] = useState("local");

  const { buildFailed, buildContext, showToast, setShowToast } =
    useContextObserver(isOpen);

  useEffect(() => {
    if (!buildFailed || !isOpen || input.trim() || analysisActionSuppressed) {
      return;
    }

    const timer = window.setTimeout(() => {
      setShowBuildAnalysisAction(true);
    }, BUILD_ANALYSIS_ACTION_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [analysisActionSuppressed, buildFailed, input, isOpen]);

  /**
   * Fetch supported file extensions on component mount.
   */
  useEffect(() => {
    const loadSupportedExtensions = async () => {
      const extensions = await fetchSupportedExtensions();
      if (extensions) {
        setSupportedExtensions(extensions);
      }
    };
    loadSupportedExtensions();
  }, []);

  /**
   * Checks the backend connection while the chatbot is open.
   */
  useEffect(() => {
    if (!isOpen) {
      return;
    }

    let isMounted = true;

    const updateBackendStatus = async () => {
      const backendConnected = await checkBackendHealth();
      if (isMounted) {
        setIsBackendConnected(backendConnected);
        setLastBackendCheck(new Date());
      }
    };

    updateBackendStatus();
    const intervalId = window.setInterval(
      updateBackendStatus,
      BACKEND_HEALTH_POLL_INTERVAL_MS,
    );

    return () => {
      isMounted = false;
      window.clearInterval(intervalId);
    };
  }, [isOpen]);

  /**
   * Fetch the configured providers on component mount.
   */
  useEffect(() => {
    const loadProviders = async () => {
      const configuredProviders = await fetchProviders();
      if (configuredProviders.length === 0) {
        return;
      }
      setProviders(configuredProviders);
      if (!configuredProviders.some((provider) => provider.id === "local")) {
        setSelectedProviderId(configuredProviders[0].id);
      }
    };
    loadProviders();
  }, []);

  /**
   * Shows the outcome of a reply that this page did not request itself.
   *
   * @param sessionId - The session that is waiting for the reply
   * @param getMessages - Waits for the reply and returns how to update the
   * messages of the session
   */
  const finishReply = useCallback(
    async (
      sessionId: string,
      getMessages: (
        signal: AbortSignal,
      ) => Promise<(messages: Message[]) => Message[]>,
    ) => {
      const controller = new AbortController();
      interruptedRepliesRef.current.set(sessionId, controller);

      const updateMessages = await getMessages(controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      interruptedRepliesRef.current.delete(sessionId);
      setSessions((prev) =>
        prev.map((s) =>
          s.id === sessionId
            ? {
                ...s,
                messages: updateMessages(s.messages),
                isLoading: false,
                loadingStatus: null,
                pendingRequest: undefined,
              }
            : s,
        ),
      );
    },
    [],
  );

  /**
   * Recovers the replies that were being generated when the page was reloaded.
   */
  useEffect(() => {
    const interruptedReplies = interruptedRepliesRef.current;

    loadChatbotSessions()
      .filter((session) => session.isLoading)
      .forEach((session) =>
        finishReply(session.id, async (signal) => {
          const reply = await waitForInterruptedReply(session, signal);
          return (messages) => (reply ? [...messages, reply] : messages);
        }),
      );

    return () => {
      interruptedReplies.forEach((controller) => controller.abort());
      interruptedReplies.clear();
    };
  }, [finishReply]);

  /**
   * Adds the chats of a closed tab to the chats of this one.
   */
  const restorePreviousChats = useCallback(async () => {
    const restored = await restoreChats();
    if (restored.length === 0) {
      return;
    }
    // A new chat can have been created in the meantime.
    setSessions((prev) => [
      ...prev,
      ...restored.filter(({ id }) => prev.every((s) => s.id !== id)),
    ]);
    setCurrentSessionId((current) => current ?? restored[0].id);
    restored
      .filter(
        ({ id, isLoading }) =>
          isLoading && !interruptedRepliesRef.current.has(id),
      )
      .forEach(({ id }) =>
        finishReply(id, async (signal) => {
          const history = await waitForCompletedHistory(id, signal);
          return (messages) => (history ? toChatMessages(history) : messages);
        }),
      );
  }, [finishReply]);

  /**
   * Restores the previous chats when the chatbot is opened without any.
   */
  const hasNoChats = sessions.length === 0;
  useEffect(() => {
    if (!isOpen || !hasNoChats) {
      return;
    }

    const restore = async () => {
      await restorePreviousChats();
    };
    restore();
  }, [isOpen, hasNoChats, restorePreviousChats]);

  /**
   * Saving the chat sessions in the session storage only
   * when the component unmounts to avoid continuos savings.
   */
  useEffect(() => {
    const handleBeforeUnload = () => {
      sessionStorage.setItem("chatbot-sessions", JSON.stringify(sessions));
      sessionStorage.setItem("chatbot-last-session-id", currentSessionId || "");
    };

    window.addEventListener("beforeunload", handleBeforeUnload);

    return () => {
      window.removeEventListener("beforeunload", handleBeforeUnload);
    };
  }, [sessions, currentSessionId]);

  /**
   * Returns the messages of a chat session.
   * @param sessionId The sessionId of the chat session.
   * @returns The messages of the chat with id equals to sessionId
   */
  const getSessionMessages = (sessionId: string | null) => {
    if (sessionId === null) {
      return [];
    }
    const chatSession = sessions.find((item) => item.id === sessionId);

    if (chatSession) {
      return chatSession.messages;
    }

    return [];
  };

  /**
   * Handles the delete process of a chat session.
   */
  const handleDeleteChat = async () => {
    if (sessionIdToDelete === null) {
      console.error("No current selected to delete");
      return;
    }

    interruptedRepliesRef.current.get(sessionIdToDelete)?.abort();
    await deleteChatSession(sessionIdToDelete);
    forgetChat(sessionIdToDelete);
    const updatedSessions = sessions.filter((s) => s.id !== sessionIdToDelete);
    setSessions(updatedSessions);
    setIsPopupOpen(false);
    setPendingLogContext(null);
    if (sessionIdToDelete === currentSessionId) {
      if (updatedSessions.length === 0) {
        // No chats left, go back to the welcome page.
        setCurrentSessionId(null);
      } else {
        setCurrentSessionId(updatedSessions[0].id);
      }
    }
  };

  /**
   * Handles the creation process of a chat session.
   */
  const handleNewChat = async () => {
    const id = await createChatSession();

    if (id === "") {
      console.error("Add error showage for a couple of seconds.");
      return;
    }

    const newSession: ChatSession = {
      id,
      messages: [],
      createdAt: new Date().toISOString(),
      isLoading: false,
      loadingStatus: null,
    };

    rememberChat(newSession);
    setSessions((prev) => [newSession, ...prev]);
    setCurrentSessionId(id);
    setPendingLogContext(null);
    setAnalysisActionSuppressed(false);
  };

  const appendMessageToCurrentSession = (message: Message) => {
    setSessions((prevSessions) =>
      prevSessions.map((session) =>
        session.id === currentSessionId
          ? { ...session, messages: [...session.messages, message] }
          : session,
      ),
    );
  };

  const handleInputChange = (value: string) => {
    setInput(value);
    if (value.trim()) {
      setShowBuildAnalysisAction(false);
    }
    if (!value.trim()) {
      setAnalysisActionSuppressed(false);
    }
    setPendingLogContext((currentContext) =>
      currentContext && !value.includes(currentContext) ? null : currentContext,
    );
  };

  /**
   * Handles the send process in a chat session.
   */

  const sendMessageWithPayload = async (messageOverride?: string) => {
    const trimmed = (messageOverride ?? input).trim();
    const hasFiles = attachedFiles.length > 0;
    let logContext =
      pendingLogContext && trimmed.includes(pendingLogContext)
        ? pendingLogContext
        : undefined;

    if (!currentSessionId) return;
    if (!trimmed && !hasFiles) return;

    let messageForRequest = trimmed;
    if (!logContext && trimmed.startsWith(ANALYZE_BUILD_INPUT_PREFIX)) {
      const editedLog = trimmed.slice(ANALYZE_BUILD_INPUT_PREFIX.length).trim();
      if (editedLog) {
        const refreshedLogContext = await fetchLogPreview(editedLog);
        if (refreshedLogContext) {
          logContext = refreshedLogContext;
          messageForRequest = ANALYZE_BUILD_MESSAGE;
        }
      }
    }

    const messageWithoutLog = removeLogContext(messageForRequest, logContext);
    const isBuildAnalysis = trimmed.startsWith(ANALYZE_BUILD_MESSAGE);
    const buildDescription =
      isBuildAnalysis && buildContext
        ? `\nBuild #${buildContext.buildNumber ?? "unknown"}${
            buildContext.displayName ? ` (${buildContext.displayName})` : ""
          }`
        : "";
    const requestMessage = `${
      messageWithoutLog || ANALYZE_BUILD_MESSAGE
    }${buildDescription}`;

    const fileAttachments = attachedFiles.map(fileToAttachment);
    const displayMessage =
      buildDisplayedMessage(messageForRequest, logContext) ||
      (hasFiles ? "📎 Attached file(s)" : "");

    const userMessage: Message = {
      id: uuidv4(),
      sender: "user",
      text: displayMessage,
      files: fileAttachments.length > 0 ? fileAttachments : undefined,
    };

    setInput("");
    setAnalysisActionSuppressed(false);
    setPendingLogContext(null);
    const diagnosisFile = logContext
      ? new File([logContext], "jenkins-build.log", { type: "text/plain" })
      : null;
    const filesToSend = diagnosisFile
      ? [...attachedFiles, diagnosisFile]
      : [...attachedFiles];
    setAttachedFiles([]);
    const isLogAnalysis =
      Boolean(logContext) || messageForRequest.includes("build failure");
    const statusMessage = isLogAnalysis
      ? getChatbotText("analyzingLogs")
      : getChatbotText("generatingMessage");

    setSessions((prev) =>
      prev.map((s) =>
        s.id === currentSessionId
          ? {
              ...s,
              isLoading: true,
              loadingStatus: statusMessage,
              pendingRequest: requestMessage,
            }
          : s,
      ),
    );
    const controller = new AbortController();
    abortControllersRef.current.set(currentSessionId, controller);

    appendMessageToCurrentSession(userMessage);

    try {
      const botReply =
        filesToSend.length > 0
          ? await fetchChatbotReplyWithFiles(
              currentSessionId,
              requestMessage || "Please analyze the attached file(s).",
              filesToSend,
              controller.signal,
              ...(selectedProviderId === "local" ? [] : [selectedProviderId]),
            )
          : selectedProviderId === "local"
            ? await fetchChatbotReply(
                currentSessionId,
                requestMessage,
                controller.signal,
              )
            : await fetchChatbotReply(
                currentSessionId,
                requestMessage,
                controller.signal,
                selectedProviderId,
              );
      // The API helpers resolve with an error message when a request is aborted.
      if (controller.signal.aborted) {
        return;
      }
      appendMessageToCurrentSession(botReply);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        // Request was intentionally cancelled
        return;
      }
      throw error;
    } finally {
      if (abortControllersRef.current.get(currentSessionId) === controller) {
        abortControllersRef.current.delete(currentSessionId);
      }
      setSessions((prev) =>
        prev.map((s) =>
          s.id === currentSessionId
            ? {
                ...s,
                isLoading: false,
                loadingStatus: null,
                pendingRequest: undefined,
              }
            : s,
        ),
      );
    }
  };

  const sendMessage = async () => {
    await sendMessageWithPayload();
  };
  const handleCancelMessage = () => {
    if (!currentSessionId) return;

    abortControllersRef.current.get(currentSessionId)?.abort();
    abortControllersRef.current.delete(currentSessionId);
    interruptedRepliesRef.current.get(currentSessionId)?.abort();

    setSessions((prev) =>
      prev.map((s) =>
        s.id === currentSessionId
          ? {
              ...s,
              isLoading: false,
              loadingStatus: null,
              pendingRequest: undefined,
            }
          : s,
      ),
    );
  };

  /**
   * Handles attaching files to the current message.
   */
  const handleFilesAttached = (files: File[]) => {
    setAttachedFiles(files);
  };

  /**
   * Handles removing a file from attachments.
   */
  const handleFileRemoved = (index: number) => {
    setAttachedFiles((prev) => prev.filter((_, i) => i !== index));
  };

  /**
   * Validates a file for upload.
   */
  const handleValidateFile = (file: File) => {
    return validateFile(file, supportedExtensions);
  };

  const getChatLoading = (): boolean => {
    const currentChat = sessions.find((chat) => chat.id === currentSessionId);
    return currentChat ? currentChat.isLoading : false;
  };

  const getChatLoadingStatus = (): string | null => {
    const currentChat = sessions.find((chat) => chat.id === currentSessionId);
    return currentChat ? currentChat.loadingStatus : null;
  };

  const openSideBar = () => {
    setIsSidebarOpen(!isSidebarOpen);
  };

  const onSwitchChat = (chatSessionId: string) => {
    openSideBar();
    setCurrentSessionId(chatSessionId);
    setPendingLogContext(null);
    setAnalysisActionSuppressed(false);
  };

  const openConfirmDeleteChatPopup = (chatSessionId: string) => {
    setSessionIdToDelete(chatSessionId);
    setIsPopupOpen(true);
  };

  const prepareBuildFailureAnalysis = async () => {
    setShowToast(false);
    setShowBuildAnalysisAction(false);
    setAnalysisActionSuppressed(true);

    if (!isOpen) {
      // The new chat is added before the chatbot opens, so opening it does not
      // restore the previous chats.
      if (hasNoChats) {
        restorePreviousChats();
      }

      const id = await createChatSession();
      if (!id) {
        console.error("Failed to create a session for build analysis.");
        return;
      }

      const newSession: ChatSession = {
        id,
        messages: [],
        createdAt: new Date().toISOString(),
        isLoading: false,
        loadingStatus: null,
      };
      rememberChat(newSession);
      setSessions((prev) => [newSession, ...prev]);
      setCurrentSessionId(id);
    }

    setIsOpen(true);

    const logs = getConsoleLogContext();

    if (logs) {
      const preview = await fetchLogPreview(logs);
      if (preview) {
        setPendingLogContext(preview);
        setInput(`${ANALYZE_BUILD_MESSAGE}\n\n${preview}`);
      } else {
        setPendingLogContext(null);
        setInput(ANALYZE_BUILD_MESSAGE);
      }
    } else {
      setPendingLogContext(null);
      setInput(ANALYZE_BUILD_MESSAGE);
    }
  };

  const handleToastDismiss = () => {
    setShowToast(false);
  };

  const getWelcomePage = () => {
    return (
      <div style={chatbotStyles.containerWelcomePage}>
        <div style={chatbotStyles.boxWelcomePage}>
          <div style={chatbotStyles.welcomePageIntro}>
            <h2 style={chatbotStyles.welcomePageH2}>
              {getChatbotText("welcomeMessage")}
            </h2>
            <p>{getChatbotText("welcomeDescription")}</p>
          </div>
          {!isBackendConnected && (
            <div style={chatbotStyles.welcomePageSetupInfo}>
              <div style={chatbotStyles.welcomePageBackendMessage}>
                <strong>{getChatbotText("backendNotConnected")}</strong>
                <p style={chatbotStyles.welcomePageBackendDetails}>
                  {getChatbotText("backendStartInstruction")}
                  <code style={chatbotStyles.welcomePageCommand}>
                    {getChatbotText("backendStartCommand")}
                  </code>
                </p>
              </div>
              <a
                href={getChatbotText("repositoryLink")}
                target="_blank"
                rel="noreferrer"
                style={chatbotStyles.welcomePageRepositoryLink}
              >
                {getChatbotText("repositoryLinkLabel")}
                <ArrowUpRight size={15} aria-hidden="true" />
              </a>
            </div>
          )}
          <button
            style={chatbotStyles.welcomePageNewChatButton}
            onClick={handleNewChat}
          >
            {getChatbotText("createNewChat")}
          </button>
        </div>
      </div>
    );
  };

  const getDeletePopup = () => {
    return (
      <div style={chatbotStyles.popupContainer}>
        <h2 style={chatbotStyles.popupTitle}>{getChatbotText("popupTitle")}</h2>
        <p style={chatbotStyles.popupMessage}>
          {getChatbotText("popupMessage")}
        </p>
        <div style={chatbotStyles.popupButtonsContainer}>
          <button
            style={chatbotStyles.popupDeleteButton}
            onClick={handleDeleteChat}
          >
            {getChatbotText("popupDeleteButton")}
          </button>
          <button
            style={chatbotStyles.popupCancelButton}
            onClick={() => {
              setIsPopupOpen(false);
              setSessionIdToDelete(null);
            }}
          >
            {getChatbotText("popupCancelButton")}
          </button>
        </div>
      </div>
    );
  };

  return (
    <>
      <button
        onClick={() => {
          setIsOpen(!isOpen);
          setShowBuildAnalysisAction(false);
        }}
        style={chatbotStyles.toggleButton}
      >
        {getChatbotText("toggleButtonLabel")}
      </button>
      {showToast && !isOpen && (
        <ProactiveToast
          onConfirm={prepareBuildFailureAnalysis}
          onDismiss={handleToastDismiss}
          buildContext={buildContext}
        />
      )}

      {isOpen && (
        <div
          style={{
            ...chatbotStyles.container,
            pointerEvents: isPopupOpen ? "none" : "auto",
          }}
        >
          {isSidebarOpen && (
            <Sidebar
              onClose={() => setIsSidebarOpen(false)}
              onCreateChat={handleNewChat}
              onSwitchChat={onSwitchChat}
              chatList={sessions}
              activeChatId={currentSessionId}
              openConfirmDeleteChatPopup={openConfirmDeleteChatPopup}
            />
          )}
          {isPopupOpen && getDeletePopup()}
          <Header
            currentSessionId={currentSessionId}
            isBackendConnected={isBackendConnected}
            lastBackendCheck={lastBackendCheck}
            openSideBar={openSideBar}
            clearMessages={openConfirmDeleteChatPopup}
            messages={getSessionMessages(currentSessionId)}
            providers={providers}
            selectedProviderId={selectedProviderId}
            onProviderChange={setSelectedProviderId}
          />
          {currentSessionId !== null ? (
            <>
              <Messages
                messages={getSessionMessages(currentSessionId)}
                isLoading={getChatLoading()}
                loadingStatus={getChatLoadingStatus()}
              />
              <Input
                input={input}
                setInput={handleInputChange}
                onSend={sendMessage}
                onCancel={handleCancelMessage}
                isLoading={getChatLoading()}
                attachedFiles={attachedFiles}
                onFilesAttached={handleFilesAttached}
                onFileRemoved={handleFileRemoved}
                enableFileUpload={true}
                validateFile={handleValidateFile}
                showBuildFailureAction={
                  showBuildAnalysisAction &&
                  buildFailed &&
                  !input.trim() &&
                  !analysisActionSuppressed
                }
                onAnalyzeBuild={prepareBuildFailureAnalysis}
              />
            </>
          ) : (
            getWelcomePage()
          )}
        </div>
      )}
    </>
  );
};
