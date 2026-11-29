import { useState, useEffect, useLayoutEffect, useRef } from "react";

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
  createBotMessage,
  fetchProviders,
  validateFile,
  fileToAttachment,
  type SupportedExtensions,
  type BackendHealth,
  type ProviderMetadata,
} from "../api/chatbot";
import { Header } from "./Header";
import { Messages } from "./Messages";
import { Sidebar } from "./Sidebar";
import { Input } from "./Input";
import { ProviderPicker } from "./ProviderPicker";
import { DeleteChatDialog } from "./DeleteChatDialog";
import { getChatbotText } from "../data/chatbotTexts";
import {
  loadChatbotSessions,
  loadChatbotLastSessionId,
} from "../utils/chatbotStorage";
import { v4 as uuidv4 } from "uuid";
import { ProactiveToast } from "./Toast";
import { useContextObserver } from "../utils/useContextObserver";
import { MessageSquareText, Plus } from "lucide-react";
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
  const abortControllerRef = useRef<AbortController | null>(null);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const restoreLauncherFocus = useRef(false);

  const [isOpen, setIsOpen] = useState(false);
  const [input, setInput] = useState("");
  const [sessions, setSessions] = useState<ChatSession[]>(loadChatbotSessions);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(
    loadChatbotLastSessionId,
  );
  const [newChatStatus, setNewChatStatus] = useState<
    "creating" | "failed" | null
  >(null);
  const [isSidebarOpen, setIsSidebarOpen] = useState<boolean>(false);
  const [deleteTarget, setDeleteTarget] = useState<{
    sessionId: string;
    trigger: HTMLButtonElement;
  } | null>(null);
  const [deletingChat, setDeletingChat] = useState(false);
  const [deleteFailed, setDeleteFailed] = useState(false);
  const deleteInFlight = useRef(false);
  const sidebarButtonRef = useRef<HTMLButtonElement>(null);
  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);
  const [supportedExtensions, setSupportedExtensions] =
    useState<SupportedExtensions | null>(null);
  const [backendHealth, setBackendHealth] = useState<BackendHealth>({
    connected: false,
  });
  const [lastBackendCheck, setLastBackendCheck] = useState<Date | null>(null);
  const [pendingLogContext, setPendingLogContext] = useState<string | null>(
    null,
  );
  const [showBuildAnalysisAction, setShowBuildAnalysisAction] = useState(false);
  const [analysisActionSuppressed, setAnalysisActionSuppressed] =
    useState(false);
  const [providers, setProviders] = useState<ProviderMetadata[]>([]);
  const [selectedProviderId, setSelectedProviderId] = useState("local");
  const localModelUnavailable =
    selectedProviderId === "local" &&
    backendHealth.connected &&
    backendHealth.localModelAvailable === false;

  const { buildFailed, buildContext, showToast, setShowToast } =
    useContextObserver(isOpen);

  useLayoutEffect(() => {
    if (isOpen) {
      panelRef.current?.focus({ preventScroll: true });
    } else if (restoreLauncherFocus.current) {
      restoreLauncherFocus.current = false;
      launcherRef.current?.focus({ preventScroll: true });
    }
  }, [isOpen]);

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
      const health = await checkBackendHealth();
      if (isMounted) {
        setBackendHealth(health);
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
    if (!deleteTarget || deleteInFlight.current) {
      return;
    }
    const { sessionId } = deleteTarget;
    deleteInFlight.current = true;
    setDeletingChat(true);
    setDeleteFailed(false);
    try {
      await deleteChatSession(sessionId);
      setSessions((current) =>
        current.filter((session) => session.id !== sessionId),
      );
      const nextSessionId =
        sessions.find((session) => session.id !== sessionId)?.id ?? null;
      setCurrentSessionId(nextSessionId);
      setPendingLogContext(null);
      setDeleteTarget(null);
    } catch {
      setDeleteFailed(true);
    } finally {
      deleteInFlight.current = false;
      setDeletingChat(false);
    }
  };

  /**
   * Handles the creation process of a chat session.
   */
  const handleNewChat = async () => {
    if (newChatStatus === "creating") return;

    setNewChatStatus("creating");
    const id = await createChatSession();

    if (!id) {
      setNewChatStatus("failed");
      return;
    }

    const newSession: ChatSession = {
      id,
      messages: [],
      createdAt: new Date().toISOString(),
      isLoading: false,
      loadingStatus: null,
    };

    setSessions((prev) => [newSession, ...prev]);
    setCurrentSessionId(id);
    setNewChatStatus(null);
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
    appendMessageToCurrentSession(userMessage);
    if (localModelUnavailable) {
      appendMessageToCurrentSession(
        createBotMessage(getChatbotText("localModelUnavailableMessage")),
      );
      return;
    }

    const isLogAnalysis =
      Boolean(logContext) || messageForRequest.includes("build failure");
    const statusMessage = isLogAnalysis
      ? getChatbotText("analyzingLogs")
      : getChatbotText("generatingMessage");

    setSessions((prev) =>
      prev.map((s) =>
        s.id === currentSessionId
          ? { ...s, isLoading: true, loadingStatus: statusMessage }
          : s,
      ),
    );
    const controller = new AbortController();
    abortControllerRef.current = controller;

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
      appendMessageToCurrentSession(botReply);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        // Request was intentionally cancelled
        return;
      }
      throw error;
    } finally {
      abortControllerRef.current = null;
      setSessions((prev) =>
        prev.map((s) =>
          s.id === currentSessionId
            ? { ...s, isLoading: false, loadingStatus: null }
            : s,
        ),
      );
    }
  };

  const sendMessage = async () => {
    await sendMessageWithPayload();
  };
  const handleCancelMessage = () => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;

    setSessions((prev) =>
      prev.map((s) =>
        s.id === currentSessionId
          ? { ...s, isLoading: false, loadingStatus: null }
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
    setIsSidebarOpen(false);
    sidebarButtonRef.current?.focus();
    setCurrentSessionId(chatSessionId);
    setPendingLogContext(null);
    setAnalysisActionSuppressed(false);
  };

  const openConfirmDeleteChatPopup = (
    sessionId: string,
    trigger: HTMLButtonElement,
  ) => {
    setDeleteFailed(false);
    setDeleteTarget({ sessionId, trigger });
  };

  const prepareBuildFailureAnalysis = async () => {
    setShowToast(false);
    setShowBuildAnalysisAction(false);
    setAnalysisActionSuppressed(true);

    if (!isOpen) {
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

  const closeChatbot = () => {
    restoreLauncherFocus.current = true;
    setIsOpen(false);
    setIsSidebarOpen(false);
    setShowBuildAnalysisAction(false);
  };

  const getWelcomePage = () => {
    return (
      <div className="chatbot-welcome">
        <div className="chatbot-welcome-content">
          <span className="chatbot-welcome-icon">
            <MessageSquareText size={24} aria-hidden="true" />
          </span>
          <div className="chatbot-welcome-intro">
            <h2>{getChatbotText("welcomeMessage")}</h2>
            <p>{getChatbotText("welcomeDescription")}</p>
          </div>
          <button
            type="button"
            className="chatbot-primary-button"
            onClick={handleNewChat}
            disabled={newChatStatus === "creating"}
          >
            <Plus size={17} aria-hidden="true" />
            {getChatbotText("createNewChat")}
          </button>
        </div>
      </div>
    );
  };

  return (
    <>
      <button
        ref={launcherRef}
        type="button"
        aria-controls="jenkins-chatbot-panel"
        aria-expanded={isOpen}
        aria-label={getChatbotText("toggleButtonLabel")}
        hidden={isOpen}
        onClick={() => setIsOpen(true)}
        className="chatbot-toggle-button"
      >
        <MessageSquareText size={21} aria-hidden="true" />
        <span>Assistant</span>
      </button>
      {showToast && !isOpen && (
        <ProactiveToast
          onConfirm={prepareBuildFailureAnalysis}
          onDismiss={handleToastDismiss}
          buildContext={buildContext}
        />
      )}

      {isOpen && (
        <section
          ref={panelRef}
          id="jenkins-chatbot-panel"
          className="chatbot-main-container"
          aria-label={getChatbotText("title")}
          tabIndex={-1}
          onKeyDown={(event) => {
            if (
              event.key !== "Escape" ||
              event.defaultPrevented ||
              deleteTarget
            )
              return;
            event.preventDefault();
            if (isSidebarOpen) {
              setIsSidebarOpen(false);
              sidebarButtonRef.current?.focus();
            } else {
              closeChatbot();
            }
          }}
        >
          {deleteTarget && (
            <DeleteChatDialog
              trigger={deleteTarget.trigger}
              fallbackFocus={sidebarButtonRef}
              deleting={deletingChat}
              failed={deleteFailed}
              onCancel={() => setDeleteTarget(null)}
              onConfirm={handleDeleteChat}
            />
          )}
          <Header
            currentSessionId={currentSessionId}
            isBackendConnected={backendHealth.connected}
            localModelUnavailable={localModelUnavailable}
            lastBackendCheck={lastBackendCheck}
            openSideBar={openSideBar}
            sidebarButtonRef={sidebarButtonRef}
            clearMessages={openConfirmDeleteChatPopup}
            messages={getSessionMessages(currentSessionId)}
            onClose={closeChatbot}
            isSidebarOpen={isSidebarOpen}
          />
          {newChatStatus && (
            <p
              className="chatbot-new-chat-status"
              role={newChatStatus === "failed" ? "alert" : "status"}
            >
              {getChatbotText(
                newChatStatus === "failed" ? "newChatFailed" : "creatingChat",
              )}
            </p>
          )}
          <div className="chatbot-workspace">
            {isSidebarOpen && (
              <Sidebar
                onClose={() => {
                  setIsSidebarOpen(false);
                  sidebarButtonRef.current?.focus();
                }}
                onCreateChat={handleNewChat}
                onSwitchChat={onSwitchChat}
                chatList={sessions}
                activeChatId={currentSessionId}
                openConfirmDeleteChatPopup={openConfirmDeleteChatPopup}
              />
            )}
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
                  modelPicker={
                    <ProviderPicker
                      providers={providers}
                      selectedProviderId={selectedProviderId}
                      onProviderChange={setSelectedProviderId}
                    />
                  }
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
        </section>
      )}
    </>
  );
};
