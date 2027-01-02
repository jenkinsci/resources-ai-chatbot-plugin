package io.jenkins.plugins.chatbot;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.Set;
import jenkins.security.csp.CspBuilder;
import jenkins.security.csp.Directive;
import org.junit.jupiter.api.Test;
import org.jvnet.hudson.test.JenkinsRule;
import org.jvnet.hudson.test.junit.jupiter.WithJenkins;

@WithJenkins
class BackendCspContributorTest {

    @Test
    void allowsTheDefaultBackend(JenkinsRule jenkins) {
        assertEquals(Set.of("'self'", "http://localhost:8000"), connectSources());
    }

    @Test
    void allowsOnlyTheOriginOfTheConfiguredBackend(JenkinsRule jenkins) throws Exception {
        BackendConfigurationTest.save("https://chatbot.example.com:8443/api/", false, "");

        assertEquals(Set.of("'self'", "https://chatbot.example.com:8443"), connectSources());
    }

    private static Set<String> connectSources() {
        String sources =
                new CspBuilder().withDefaultContributions().buildDirectives().getOrDefault(Directive.CONNECT_SRC, "");
        return Set.of(sources.split(" "));
    }
}
