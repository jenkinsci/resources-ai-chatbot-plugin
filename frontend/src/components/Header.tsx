import { getChatbotText } from "../data/chatbotTexts";
import {
  exportAsTxt,
  exportAsMd,
  exportAsDocx,
  exportAsPdf,
} from "../utils/exportchat";
import type { Message } from "../model/Message";
import { type Ref, useEffect, useRef, useState } from "react";
import { Download, Trash2, FileText, FileCode } from "lucide-react";
import { AssistantIcon } from "./AssistantIcon";

const exportFormats = [
  {
    label: "Plain text",
    extension: ".txt",
    icon: FileText,
    download: exportAsTxt,
  },
  { label: "Markdown", extension: ".md", icon: FileCode, download: exportAsMd },
  { label: "Word", extension: ".docx", icon: FileText, download: exportAsDocx },
  { label: "PDF", extension: ".pdf", icon: FileText, download: exportAsPdf },
];

/**
 * Props for the Header component.
 */
export interface HeaderProps {
  currentSessionId: string | null;
  isBackendConnected?: boolean;
  localModelUnavailable?: boolean;
  lastBackendCheck?: Date | null;
  clearMessages: (chatSessionId: string, trigger: HTMLButtonElement) => void;
  openSideBar: () => void;
  isSidebarOpen?: boolean;
  onClose?: () => void;
  theme?: "light" | "dark";
  onToggleTheme?: () => void;
  sidebarButtonRef?: Ref<HTMLButtonElement>;
  messages: Message[];
}

/**
 * Header renders the top section of the chatbot panel, including the title and
 * a button to clear the current conversation. It receives a callback to handle
 * message clearing, typically triggered by user interaction.
 */
export const Header = ({
  currentSessionId,
  isBackendConnected = false,
  localModelUnavailable = false,
  lastBackendCheck = null,
  clearMessages,
  openSideBar,
  sidebarButtonRef,
  isSidebarOpen = false,
  onClose,
  theme = "light",
  onToggleTheme,
  messages,
}: HeaderProps) => {
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [showBackendStatusTooltip, setShowBackendStatusTooltip] =
    useState(false);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);
  const exportButtonRef = useRef<HTMLButtonElement>(null);
  const lastCheckedLabel = lastBackendCheck
    ? `${getChatbotText("lastChecked")} ${lastBackendCheck.toLocaleTimeString()}`
    : getChatbotText("lastCheckPending");
  const connectionState = localModelUnavailable
    ? "model-unavailable"
    : isBackendConnected
      ? "connected"
      : lastBackendCheck
        ? "offline"
        : "checking";
  const connectionLabel = {
    "model-unavailable": getChatbotText("localModelUnavailable"),
    connected: "Connected",
    offline: "Offline",
    checking: "Connecting…",
  }[connectionState];

  const runExport = async (
    download: (messages: Message[]) => void | Promise<void>,
  ) => {
    try {
      await download(messages);
    } catch (error) {
      console.error("Chat export failed:", error);
      alert("Could not export the chat. Reload the page and try again.");
    }
  };

  useEffect(() => {
    if (!showExportMenu) return;

    const handleClickOutside = (event: PointerEvent) => {
      if (!exportMenuRef.current?.contains(event.target as Node)) {
        setShowExportMenu(false);
      }
    };

    document.addEventListener("pointerdown", handleClickOutside);
    return () =>
      document.removeEventListener("pointerdown", handleClickOutside);
  }, [showExportMenu]);

  const closeExportMenu = () => {
    setShowExportMenu(false);
    exportButtonRef.current?.focus();
  };

  return (
    <header
      className="chatbot-header"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        if (showExportMenu) {
          event.preventDefault();
          closeExportMenu();
        } else if (showBackendStatusTooltip) {
          event.preventDefault();
          setShowBackendStatusTooltip(false);
        }
      }}
    >
      <button
        ref={sidebarButtonRef}
        onClick={openSideBar}
        type="button"
        className="chatbot-icon-button chatbot-header-history"
        aria-label="Toggle sidebar"
        aria-expanded={isSidebarOpen}
        aria-controls={isSidebarOpen ? "chatbot-history" : undefined}
        title="Chat history"
      >
        <AssistantIcon name="menu" />
      </button>
      <h2 className="chatbot-sr-only">{getChatbotText("title")}</h2>
      <span
        className="chatbot-connection"
        onMouseEnter={() => setShowBackendStatusTooltip(true)}
        onMouseLeave={() => setShowBackendStatusTooltip(false)}
        onFocus={() => setShowBackendStatusTooltip(true)}
        onBlur={() => setShowBackendStatusTooltip(false)}
        tabIndex={0}
        aria-describedby={
          showBackendStatusTooltip ? "chatbot-backend-tooltip" : undefined
        }
      >
        <span
          aria-hidden="true"
          className="chatbot-connection-dot"
          data-state={connectionState}
        />
        <span role="status">{connectionLabel}</span>
        {showBackendStatusTooltip && (
          <span
            id="chatbot-backend-tooltip"
            role="tooltip"
            className="chatbot-backend-tooltip"
          >
            <span>
              {localModelUnavailable
                ? getChatbotText("localModelUnavailableMessage")
                : isBackendConnected
                  ? getChatbotText("backendConnected")
                  : lastBackendCheck
                    ? getChatbotText("backendNotConnected")
                    : "Checking the Assistant service"}
            </span>
            <span>{lastCheckedLabel}</span>
          </span>
        )}
      </span>
      <div className="chatbot-header-actions">
        {currentSessionId !== null && (
          <div className="chatbot-header-tools">
            <div
              className="chatbot-header-export"
              ref={exportMenuRef}
              onBlur={(event) => {
                if (
                  event.relatedTarget &&
                  !event.currentTarget.contains(event.relatedTarget)
                ) {
                  setShowExportMenu(false);
                }
              }}
            >
              <button
                ref={exportButtonRef}
                onClick={() => setShowExportMenu((prev) => !prev)}
                type="button"
                className="chatbot-icon-button"
                aria-expanded={showExportMenu}
                aria-controls={
                  showExportMenu ? "chatbot-export-formats" : undefined
                }
                aria-label={getChatbotText("exportChat")}
                title={getChatbotText("exportChat")}
              >
                <Download size={16} aria-hidden="true" />
              </button>
              {showExportMenu && (
                <div
                  id="chatbot-export-formats"
                  className="chatbot-export-menu"
                  role="group"
                  aria-label="Export formats"
                >
                  {exportFormats.map(
                    ({ label, extension, icon: Icon, download }) => (
                      <button
                        key={extension}
                        type="button"
                        onClick={() => {
                          void runExport(download);
                          closeExportMenu();
                        }}
                      >
                        <Icon size={15} aria-hidden="true" />
                        <span>{label}</span>
                        <small>{extension}</small>
                      </button>
                    ),
                  )}
                </div>
              )}
            </div>
            <button
              onClick={(event) =>
                clearMessages(currentSessionId, event.currentTarget)
              }
              type="button"
              className="chatbot-icon-button"
              title={getChatbotText("clearChat")}
              aria-label={getChatbotText("clearChat")}
            >
              <Trash2 size={16} aria-hidden="true" />
            </button>
          </div>
        )}
        {onToggleTheme && (
          <button
            type="button"
            className="chatbot-icon-button chatbot-theme-button"
            onClick={onToggleTheme}
            aria-label="Toggle theme"
            aria-pressed={theme === "dark"}
            title="Toggle theme"
          >
            <AssistantIcon name={theme === "dark" ? "moon" : "sun"} />
          </button>
        )}
        {onClose && (
          <button
            type="button"
            className="chatbot-icon-button chatbot-header-close"
            onClick={onClose}
            aria-label="Close assistant"
            title="Close assistant"
          >
            <AssistantIcon name="close" />
          </button>
        )}
      </div>
    </header>
  );
};
