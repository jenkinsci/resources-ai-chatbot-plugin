package io.jenkins.plugins.chatbot;

import hudson.Extension;
import hudson.model.PageDecorator;

@Extension
public class ChatbotGlobalDecorator extends PageDecorator {
    public ChatbotGlobalDecorator() {
        super(ChatbotGlobalDecorator.class);
    }

    /**
     * Returns the WebSocket base URL for ticket-authenticated streaming directly
     * to the Python backend (Issue #167).
     */
    public String getWsBaseUrl() {
        return ChatbotRootAction.toWebSocketUrl(ChatbotRootAction.DEFAULT_PYTHON_BACKEND_URL);
    }
}
