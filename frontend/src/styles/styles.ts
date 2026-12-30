import { type CSSProperties } from "react";

/**
 * Styles used throughout the chatbot UI components.
 * These are organized by component responsibility
 * (e.g. Chatbot, Input, Header, Messages).
 */
export const chatbotStyles = {
  // Chatbot

  popupTitle: {
    fontSize: "1.125rem",
    fontWeight: "bold",
    color: "var(--chatbot-text)",
    margin: "0 0 8px 0",
    textAlign: "center",
  } as CSSProperties,

  popupMessage: {
    fontSize: "0.875rem",
    textAlign: "center",
    color: "var(--chatbot-muted)",
    lineHeight: "1.4",
    margin: "0 0 1.25rem 0",
  } as CSSProperties,

  popupButtonsContainer: {
    display: "flex",
    justifyContent: "center",
    gap: "0.75rem",
    width: "100%",
  } as CSSProperties,

  popupDeleteButton: {
    backgroundColor: "#dc2626",
    color: "#ffffff",
    padding: "8px 18px",
    border: "none",
    borderRadius: "6px",
    cursor: "pointer",
    fontSize: "0.875rem",
    fontWeight: "500",
    transition: "background-color 150ms ease",
  } as CSSProperties,

  popupCancelButton: {
    backgroundColor: "#4b5563",
    color: "#ffffff",
    padding: "8px 18px",
    border: "none",
    borderRadius: "6px",
    cursor: "pointer",
    fontSize: "0.875rem",
    fontWeight: "500",
    transition: "background-color 150ms ease",
  } as CSSProperties,

  // Input

  buildFailureActionBar: {
    display: "flex",
    justifyContent: "center",
    padding: "10px 12px",
    backgroundColor: "transparent",
  } as CSSProperties,

  analyzeBuildButton: {
    width: "fit-content",
    minHeight: "36px",
    padding: "8px 14px",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    gap: "6px",
    border: "1px solid #b8cde5",
    borderRadius: "6px",
    backgroundColor: "#eef4fb",
    color: "#0b66d4",
    cursor: "pointer",
    fontSize: "13px",
    fontWeight: 600,
    lineHeight: 1.2,
    transition: "background-color 150ms ease, transform 120ms ease",
  } as CSSProperties,

  providerOptionIcon: {
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    width: "32px",
    minWidth: "32px",
    height: "32px",
    border: "1px solid var(--chatbot-provider-icon-border)",
    borderRadius: "8px",
    backgroundColor: "var(--chatbot-provider-icon-surface)",
    overflow: "hidden",
  } as CSSProperties,

  providerOptionLogo: {
    display: "block",
    width: "18px",
    height: "18px",
    objectFit: "contain",
  } as CSSProperties,

  providerOptionText: {
    display: "flex",
    flexDirection: "column",
    minWidth: 0,
    flex: 1,
    gap: "2px",
  } as CSSProperties,

  providerOptionLabel: {
    fontSize: "14px",
    fontWeight: 600,
    lineHeight: "18px",
    overflowWrap: "anywhere",
  } as CSSProperties,

  providerOptionModel: {
    overflow: "hidden",
    color: "var(--chatbot-provider-model)",
    fontSize: "11px",
    fontFamily:
      "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
    lineHeight: "16px",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  } as CSSProperties,

  // File attachments in messages
  messageFilesContainer: {
    display: "flex",
    flexDirection: "column",
    gap: "8px",
  } as CSSProperties,

  fileAttachmentContainer: {
    display: "flex",
    alignItems: "center",
    gap: "8px",
    padding: "8px",
    backgroundColor: "rgba(255, 255, 255, 0.1)",
    borderRadius: "8px",
    maxWidth: "100%",
  } as CSSProperties,

  imagePreview: {
    maxWidth: "200px",
    maxHeight: "150px",
    borderRadius: "4px",
    objectFit: "contain" as const,
  } as CSSProperties,

  textFileIcon: {
    fontSize: "24px",
    flexShrink: 0,
  } as CSSProperties,

  fileAttachmentInfo: {
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
  } as CSSProperties,

  fileAttachmentName: {
    fontSize: "12px",
    fontWeight: "500",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  } as CSSProperties,

  fileAttachmentSize: {
    fontSize: "10px",
    opacity: 0.8,
  } as CSSProperties,

  // Code block and pipeline validation styles
  codeBlockContent: {
    margin: 0,
    padding: "12px",
    overflowX: "auto",
    lineHeight: "1.5",
    whiteSpace: "pre",
    overflowWrap: "normal",
    backgroundColor: "var(--chatbot-surface)",
    color: "var(--chatbot-text)",
    fontFamily: "monospace",
    fontSize: "0.8rem",
    overflowY: "auto",
    boxSizing: "border-box",
  } as CSSProperties,

  validationBanner: (isValid: boolean, hasWarnings = false): CSSProperties => ({
    padding: "8px 12px",
    borderTop: "1px solid var(--chatbot-border)",
    borderInlineStart: !isValid
      ? "3px solid var(--error-color, #b91c1c)"
      : hasWarnings
        ? "3px solid var(--warning-color, #a15c00)"
        : "3px solid var(--success-color, #15803d)",
    backgroundColor: "var(--chatbot-subtle)",
    color: "var(--chatbot-text)",
    fontSize: "0.8rem",
    display: "flex",
    flexDirection: "column",
    gap: "4px",
    overflowWrap: "anywhere",
  }),

  // Toast Notification
  toastContainer: {
    position: "fixed",
    bottom: "var(--chatbot-toast-bottom)",
    right: "var(--chatbot-edge-right)",
    boxSizing: "border-box",
    width:
      "min(320px, calc(100vw - var(--chatbot-edge-left) - var(--chatbot-edge-right)))",
    backgroundColor: "var(--chatbot-surface)",
    border: "1px solid var(--chatbot-border)",
    borderRadius: "0.75rem",
    boxShadow: "0 3px 8px rgba(0, 0, 0, 0.12)",
    padding: "12px",
    zIndex: 1000,
    display: "flex",
    flexDirection: "column",
    gap: "10px",
    animation: "fadeIn 0.3s ease-in-out",
  } as CSSProperties,

  toastHeader: {
    display: "flex",
    alignItems: "center",
    gap: "0.5rem",
    fontWeight: "bold",
    fontSize: "0.9rem",
    color: "var(--chatbot-text)",
  } as CSSProperties,

  toastContent: {
    display: "flex",
    flexDirection: "column",
    gap: "5px",
    fontSize: "0.85rem",
    color: "var(--chatbot-muted)",
  } as CSSProperties,

  toastFailureText: {
    color: "var(--chatbot-text)",
    fontSize: "0.9rem",
    fontWeight: 700,
  } as CSSProperties,

  toastActions: {
    display: "flex",
    justifyContent: "flex-end",
    alignItems: "center",
    gap: "8px",
  } as CSSProperties,

  toastConfirmButton: {
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    gap: "6px",
    minHeight: "36px",
    padding: "8px 14px",
    backgroundColor: "var(--chatbot-primary)",
    color: "#ffffff",
    border: "1px solid #0958b6",
    borderRadius: "6px",
    fontSize: "13px",
    fontWeight: 600,
    cursor: "pointer",
  } as CSSProperties,

  toastCancelButton: {
    backgroundColor: "transparent",
    color: "var(--chatbot-muted)",
    border: "none",
    borderRadius: "6px",
    padding: "8px 10px",
    fontSize: "13px",
    cursor: "pointer",
  } as CSSProperties,
};
