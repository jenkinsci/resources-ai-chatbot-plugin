package io.jenkins.plugins.chatbot;

import hudson.Extension;
import hudson.model.PageDecorator;
import hudson.security.csrf.CrumbIssuer;
import jenkins.model.Jenkins;
import org.kohsuke.stapler.Stapler;
import org.kohsuke.stapler.StaplerRequest2;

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

    /**
     * Returns the Jenkins CSRF crumb request header name, or empty string if CSRF protection is disabled.
     */
    public String getCrumbRequestField() {
        CrumbIssuer issuer = Jenkins.get().getCrumbIssuer();
        return issuer != null ? issuer.getCrumbRequestField() : "";
    }

    /**
     * Returns the Jenkins CSRF crumb token for the current request, or empty string if CSRF protection is disabled.
     */
    public String getCrumb() {
        CrumbIssuer issuer = Jenkins.get().getCrumbIssuer();
        StaplerRequest2 request = Stapler.getCurrentRequest2();
        if (issuer == null || request == null) {
            return "";
        }
        String crumb = issuer.getCrumb(request);
        return crumb != null ? crumb : "";
    }
}
