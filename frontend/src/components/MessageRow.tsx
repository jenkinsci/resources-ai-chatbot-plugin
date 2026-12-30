import { useRef, useState, type ReactNode } from "react";
import { AssistantIcon } from "./AssistantIcon";
import type { Message } from "../model/Message";
import { useClipboard } from "./useClipboard";

const messageTime = new Intl.DateTimeFormat([], {
  hour: "2-digit",
  minute: "2-digit",
});

interface Props {
  children: ReactNode;
  message: Message;
  prompt?: Message;
  onSendPrompt?: (text: string) => void;
}

export function MessageRow({ children, message, prompt, onSendPrompt }: Props) {
  const { copyStatus, handleCopy } = useClipboard(message.text, 1500);
  const [draft, setDraft] = useState<string | null>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const user = message.sender === "user";
  const time = message.createdAt && new Date(message.createdAt);
  // Saved file previews do not contain the original upload.
  const canResend =
    prompt?.sender === "user" &&
    !prompt.files?.length &&
    prompt.text.trim() &&
    onSendPrompt;
  const cancelEdit = () => {
    setDraft(null);
    requestAnimationFrame(() => editButton.current?.focus());
  };
  return (
    <div
      className="chatbot-message-row"
      data-sender={message.sender}
      data-created={message.createdAt}
    >
      {draft === null ? (
        <>
          {children}
          <div className="chatbot-message-meta">
            {time && Number.isFinite(time.getTime()) && (
              <time dateTime={message.createdAt}>
                {messageTime.format(time)}
              </time>
            )}
            <div className="chatbot-message-actions">
              {user && canResend && (
                <button
                  type="button"
                  ref={editButton}
                  title="Edit message"
                  onClick={() => setDraft(message.text)}
                >
                  <AssistantIcon name="edit" size={15} />
                </button>
              )}
              <button type="button" title="Copy message" onClick={handleCopy}>
                <AssistantIcon
                  name={copyStatus === "copied" ? "check" : "copy"}
                  size={15}
                />
              </button>
              {!user && canResend && (
                <button
                  type="button"
                  title="Retry"
                  onClick={() => onSendPrompt(prompt.text)}
                >
                  <AssistantIcon name="retry" size={15} />
                </button>
              )}
            </div>
            <span
              aria-live="polite"
              className={
                copyStatus === "failed" ? undefined : "chatbot-sr-only"
              }
            >
              {copyStatus === "failed"
                ? "Could not copy message."
                : copyStatus === "copied"
                  ? "Message copied."
                  : ""}
            </span>
          </div>
        </>
      ) : (
        <form
          className="chatbot-edit chatbot-message-edit"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canResend || !draft.trim()) return;
            onSendPrompt(draft.trim());
            setDraft(null);
          }}
        >
          <textarea
            autoFocus
            aria-label="Edit message"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              } else if (event.key === "Escape") {
                event.preventDefault();
                cancelEdit();
              }
            }}
          />
          <button type="button" onClick={cancelEdit}>
            Cancel
          </button>
          <button type="submit" disabled={!canResend || !draft.trim()}>
            Confirm
          </button>
        </form>
      )}
    </div>
  );
}
