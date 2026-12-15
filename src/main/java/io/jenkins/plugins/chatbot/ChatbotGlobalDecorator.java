package io.jenkins.plugins.chatbot;

import hudson.Extension;
import hudson.model.PageDecorator;

@Extension
public class ChatbotGlobalDecorator extends PageDecorator {
    /**
     * Returns the configured FastAPI backend URL for the Jelly view.
     *
     * @return the configured backend URL
     */
    public String getBackendUrl() {
        return BackendConfiguration.get().getBackendUrl();
    }

    /**
     * Returns the WebSocket base URL for ticket-authenticated streaming directly
     * to the Python backend (Issue #167).
     */
    public String getWsBaseUrl() {
        return ChatbotRootAction.toWebSocketUrl(getBackendUrl());
    }
}
