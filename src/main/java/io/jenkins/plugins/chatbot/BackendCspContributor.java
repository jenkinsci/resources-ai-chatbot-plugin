package io.jenkins.plugins.chatbot;

import hudson.Extension;
import jenkins.security.csp.AvatarContributor;
import jenkins.security.csp.Contributor;
import jenkins.security.csp.CspBuilder;
import jenkins.security.csp.Directive;

/**
 * Lets the browser call the configured backend when Jenkins enforces Content Security Policy.
 */
@Extension
public class BackendCspContributor implements Contributor {

    @Override
    public void apply(CspBuilder cspBuilder) {
        String backendUrl = BackendConfiguration.get().getBackendUrl();
        cspBuilder.add(Directive.CONNECT_SRC, AvatarContributor.extractDomainFromUrl(backendUrl));
    }
}
