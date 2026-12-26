import { useState } from "react";
import type { ChatSession } from "../model/ChatSession";
import { getChatbotText } from "../data/chatbotTexts";
import { Pencil, Trash2, X, Check } from "lucide-react";

/**
 * Props for the Sidebar component.
 */
export interface SidebarProps {
  onClose: () => void;
  onRename?: (id: string, title: string) => void;
  onCreateChat: () => void;
  onSwitchChat: (chatSessionId: string) => void;
  openConfirmDeleteChatPopup: (
    chatSessionId: string,
    trigger: HTMLButtonElement,
  ) => void;
  chatList: ChatSession[];
  activeChatId: string | null;
}

/**
 * Sidebar renders the sidebar section of the chatbot UI, including the button to
 * create new chats, and the list of active chats.
 */
export const Sidebar = ({
  onClose,
  onRename,
  onCreateChat,
  onSwitchChat,
  openConfirmDeleteChatPopup,
  chatList,
  activeChatId,
}: SidebarProps) => {
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const getChatName = (chat: ChatSession, index: number) => {
    if (chat.title) return chat.title;
    if (chat.messages.length > 0) {
      const firstMessage = chat.messages[0].text;
      return firstMessage.length > 25
        ? `${firstMessage.slice(0, 25).trim()}...`
        : firstMessage;
    }

    return `Chat ${index + 1}`;
  };

  return (
    <aside
      className="chatbot-sidebar"
      aria-label="Chat history"
      id="chatbot-history"
    >
      <button type="button" className="chatbot-history-close" onClick={onClose}>
        Close sidebar
      </button>

      <button
        type="button"
        onClick={() => {
          onClose();
          onCreateChat();
        }}
        className="chatbot-history-new"
      >
        {getChatbotText("sidebarCreateNewChat")}
      </button>

      <div className="chatbot-history-list">
        {chatList.length === 0 ? (
          <p className="chatbot-history-empty">
            {getChatbotText("sidebarNoActiveChats")}
          </p>
        ) : (
          chatList.map((chat, index) => {
            const isActive = chat.id === activeChatId;
            const date = new Date(
              chat.messages[chat.messages.length - 1]?.createdAt ??
                chat.createdAt,
            );
            if (editing === chat.id)
              return (
                <form
                  key={chat.id}
                  className="chatbot-edit"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (title.trim()) {
                      onRename?.(chat.id, title.trim());
                      setEditing(null);
                    }
                  }}
                >
                  <input
                    aria-label="Chat title"
                    value={title}
                    maxLength={100}
                    onChange={(event) => setTitle(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Escape") {
                        event.preventDefault();
                        setEditing(null);
                      }
                    }}
                  />
                  <button
                    type="submit"
                    title="Save title"
                    disabled={!title.trim()}
                  >
                    <Check size={16} />
                  </button>
                  <button
                    type="button"
                    title="Cancel rename"
                    onClick={() => setEditing(null)}
                  >
                    <X size={16} />
                  </button>
                </form>
              );
            return (
              <div key={chat.id} className="chatbot-history-row">
                <button
                  type="button"
                  className="chatbot-history-item"
                  aria-current={isActive ? "true" : undefined}
                  title={chat.title || chat.messages[0]?.text || undefined}
                  onClick={() => onSwitchChat(chat.id)}
                >
                  <span>{getChatName(chat, index)}</span>
                  {Number.isFinite(date.getTime()) && (
                    <time aria-hidden="true" dateTime={date.toISOString()}>
                      {date.toLocaleDateString()}
                    </time>
                  )}
                </button>
                {onRename && (
                  <button
                    type="button"
                    className="chatbot-icon-button"
                    title="Rename chat"
                    onClick={() => {
                      setEditing(chat.id);
                      setTitle(getChatName(chat, index));
                    }}
                  >
                    <Pencil size={17} />
                  </button>
                )}
                <button
                  type="button"
                  className="chatbot-icon-button chatbot-history-delete"
                  onClick={(e) => {
                    e.stopPropagation();
                    openConfirmDeleteChatPopup(chat.id, e.currentTarget);
                  }}
                  aria-label="Delete Chat"
                >
                  <Trash2 size={15} aria-hidden="true" />
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
