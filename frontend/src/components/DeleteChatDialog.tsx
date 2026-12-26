import {
  type PointerEvent,
  type RefObject,
  useEffect,
  useId,
  useRef,
} from "react";
import { getChatbotText } from "../data/chatbotTexts";
import { chatbotStyles } from "../styles/styles";

interface DeleteChatDialogProps {
  trigger: HTMLButtonElement;
  fallbackFocus: RefObject<HTMLButtonElement | null>;
  deleting: boolean;
  failed: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

const isBackdrop = (event: PointerEvent<HTMLDialogElement>) => {
  const dialog = event.currentTarget;
  const bounds = dialog.getBoundingClientRect();
  return (
    event.target === dialog &&
    (event.clientX < bounds.left ||
      event.clientX >= bounds.right ||
      event.clientY < bounds.top ||
      event.clientY >= bounds.bottom)
  );
};

export const DeleteChatDialog = ({
  trigger,
  fallbackFocus,
  deleting,
  failed,
  onCancel,
  onConfirm,
}: DeleteChatDialogProps) => {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const backdropPointer = useRef<number | null>(null);
  const backdropClick = useRef(false);
  const titleId = useId();
  const messageId = useId();

  useEffect(() => {
    const dialog = dialogRef.current!;
    const fallback = fallbackFocus.current;
    dialog.showModal();
    cancelRef.current?.focus();

    return () => {
      dialog.close();
      const opener = trigger.isConnected ? trigger : fallback;
      if (opener?.isConnected) {
        opener.focus();
      }
    };
  }, [trigger, fallbackFocus]);

  return (
    <dialog
      ref={dialogRef}
      className="chatbot-delete-dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={messageId}
      onCancel={(event) => {
        event.preventDefault();
        if (!deleting) {
          onCancel();
        }
      }}
      onKeyDown={(event) => {
        if (event.key !== "Tab") {
          return;
        }
        const edge = event.shiftKey ? confirmRef.current : cancelRef.current;
        if (event.target === edge) {
          event.preventDefault();
          const next = event.shiftKey ? cancelRef.current : confirmRef.current;
          next?.focus();
        }
      }}
      onPointerDown={(event) => {
        backdropClick.current = false;
        backdropPointer.current =
          event.button === 0 && isBackdrop(event) ? event.pointerId : null;
      }}
      onPointerUp={(event) => {
        backdropClick.current =
          backdropPointer.current === event.pointerId && isBackdrop(event);
        backdropPointer.current = null;
      }}
      onPointerCancel={() => {
        backdropPointer.current = null;
        backdropClick.current = false;
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget && backdropClick.current) {
          event.stopPropagation();
          if (!deleting) {
            onCancel();
          }
        }
        backdropClick.current = false;
      }}
    >
      <h2 id={titleId} style={chatbotStyles.popupTitle}>
        {getChatbotText("popupTitle")}
      </h2>
      <p id={messageId} style={chatbotStyles.popupMessage}>
        {getChatbotText("popupMessage")}
      </p>
      <div style={chatbotStyles.popupButtonsContainer}>
        <button
          type="button"
          ref={confirmRef}
          style={chatbotStyles.popupDeleteButton}
          aria-disabled={deleting}
          onClick={onConfirm}
        >
          {deleting ? "Deleting…" : getChatbotText("popupDeleteButton")}
        </button>
        <button
          type="button"
          ref={cancelRef}
          style={chatbotStyles.popupCancelButton}
          aria-disabled={deleting}
          onClick={() => {
            if (!deleting) {
              onCancel();
            }
          }}
        >
          {getChatbotText("popupCancelButton")}
        </button>
      </div>
      {failed && <p role="alert">Could not delete this chat. Try again.</p>}
    </dialog>
  );
};
