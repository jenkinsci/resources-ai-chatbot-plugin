import type { ChatSession } from "../model/ChatSession";
import { getChatbotText } from "../data/chatbotTexts";
import { SquarePen, Trash2, X } from "lucide-react";

/**
 * Props for the Sidebar component.
 */
export interface SidebarProps {
  onClose: () => void;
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
  onCreateChat,
  onSwitchChat,
  openConfirmDeleteChatPopup,
  chatList,
  activeChatId,
}: SidebarProps) => {
  const getChatName = (chat: ChatSession, index: number) => {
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
      <div className="chatbot-history-header">
        <h3>Chat history</h3>
        <button
          type="button"
          onClick={onClose}
          className="chatbot-icon-button"
          aria-label="Close sidebar"
        >
          <X size={17} aria-hidden="true" />
        </button>
      </div>

      <button
        type="button"
        onClick={() => {
          onClose();
          onCreateChat();
        }}
        className="chatbot-history-new"
      >
        <SquarePen size={16} aria-hidden="true" />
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
            return (
              <div key={chat.id} className="chatbot-history-row">
                <button
                  type="button"
                  className="chatbot-history-item"
                  aria-current={isActive ? "true" : undefined}
                  title={chat.messages[0]?.text || undefined}
                  onClick={() => onSwitchChat(chat.id)}
                >
                  {getChatName(chat, index)}
                </button>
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
