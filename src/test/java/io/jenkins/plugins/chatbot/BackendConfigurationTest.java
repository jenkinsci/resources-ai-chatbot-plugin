package io.jenkins.plugins.chatbot;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import hudson.model.Descriptor;
import hudson.model.User;
import hudson.security.ACL;
import hudson.security.ACLContext;
import hudson.security.AccessDeniedException3;
import hudson.util.FormValidation;
import java.io.File;
import java.io.IOException;
import java.net.URL;
import jenkins.model.Jenkins;
import net.sf.json.JSONObject;
import org.htmlunit.HttpMethod;
import org.htmlunit.WebRequest;
import org.htmlunit.html.HtmlForm;
import org.htmlunit.html.HtmlInput;
import org.htmlunit.html.HtmlRadioButtonInput;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.jvnet.hudson.test.JenkinsRule;
import org.jvnet.hudson.test.MockAuthorizationStrategy;
import org.jvnet.hudson.test.junit.jupiter.WithJenkins;
import org.jvnet.hudson.test.recipes.LocalData;
import org.kohsuke.stapler.StaplerRequest2;

@WithJenkins
class BackendConfigurationTest {

    @Test
    void usesLocalhostAsTheDefaultBackendUrl(JenkinsRule jenkins) {
        BackendConfiguration configuration = new BackendConfiguration();

        assertEquals("http://localhost:8000", configuration.getBackendUrl());
    }

    @Test
    void savesAnExternalBackend(JenkinsRule jenkins) throws Exception {
        BackendConfiguration configuration = BackendConfiguration.get();

        save("http://localhost:9000/", false, null);

        assertEquals("http://localhost:9000", configuration.getBackendUrl());
        assertFalse(configuration.isAutoStartBackend());
    }

    @Test
    void rejectsAutoStartWithoutBackendDirectory(JenkinsRule jenkins) {
        Descriptor.FormException exception =
                assertThrows(Descriptor.FormException.class, () -> save("http://localhost:8000", true, ""));

        assertEquals("backendDirectory", exception.getFormField());
    }

    @Test
    void rejectsAutoStartForRemoteBackendUrl(JenkinsRule jenkins, @TempDir File directory) throws IOException {
        BackendProcessTest.createBackendDirectory(directory);

        Descriptor.FormException exception = assertThrows(
                Descriptor.FormException.class, () -> save("https://chatbot.example.com", true, directory.getPath()));

        assertEquals("backendUrl", exception.getFormField());
    }

    @Test
    void rejectsAutoStartForBackendUrlWithoutPort(JenkinsRule jenkins, @TempDir File directory) throws IOException {
        BackendProcessTest.createBackendDirectory(directory);

        Descriptor.FormException exception =
                assertThrows(Descriptor.FormException.class, () -> save("http://localhost", true, directory.getPath()));

        assertEquals("backendUrl", exception.getFormField());
    }

    @Test
    void keepsTheDirectoryWhileAnExternalBackendIsUsed(JenkinsRule jenkins, @TempDir File directory) throws Exception {
        BackendProcessTest.createBackendDirectory(directory);
        String url = BackendProcessTest.freeUrl();
        save(url, true, directory.getPath());

        save("https://chatbot.example.com", false, null);

        BackendConfiguration configuration = BackendConfiguration.get();
        assertFalse(configuration.isAutoStartBackend());
        assertEquals("https://chatbot.example.com", configuration.getBackendUrl());
        assertEquals(directory.getPath(), configuration.getBackendDirectory());
        assertEquals("http://localhost:8000", configuration.getLocalBackendUrl());
    }

    @Test
    @LocalData
    void keepsAutoStartSettingsSavedByAnOlderVersion(JenkinsRule jenkins) throws Exception {
        BackendConfiguration configuration = BackendConfiguration.get();

        assertTrue(configuration.isAutoStartBackend());
        assertEquals("http://localhost:8765", configuration.getBackendUrl());
        assertEquals("/opt/chatbot-core", configuration.getBackendDirectory());
        assertTrue(radio(settingsForm(jenkins), "local").isChecked());
    }

    @Test
    void savingTheUnchangedFormKeepsAnExternalBackend(JenkinsRule jenkins) throws Exception {
        save("https://chatbot.example.com", false, null);

        jenkins.configRoundtrip();

        BackendConfiguration configuration = BackendConfiguration.get();
        assertFalse(configuration.isAutoStartBackend());
        assertEquals("https://chatbot.example.com", configuration.getBackendUrl());
    }

    @Test
    void switchesFromAnExternalToALocalBackendInTheForm(JenkinsRule jenkins, @TempDir File directory) throws Exception {
        BackendProcessTest.createBackendDirectory(directory);
        save("https://chatbot.example.com", false, null);

        HtmlForm form = settingsForm(jenkins);
        assertTrue(radio(form, "external").isChecked());
        radio(form, "local").click();
        HtmlInput directoryInput = form.getInputByName("_.backendDirectory");
        directoryInput.setValue(directory.getPath());
        jenkins.submit(form);

        BackendConfiguration configuration = BackendConfiguration.get();
        assertTrue(configuration.isAutoStartBackend());
        assertEquals("http://localhost:8000", configuration.getBackendUrl());
        assertEquals(directory.getPath(), configuration.getBackendDirectory());
    }

    @Test
    void testConnectionReportsARunningBackend(JenkinsRule jenkins) throws Exception {
        HttpServer server = BackendProcessTest.startServer("{\"status\":\"healthy\",\"llm_available\":true}");
        try {
            FormValidation result = testConnection(BackendProcessTest.urlOf(server) + "/");

            assertEquals(FormValidation.Kind.OK, result.kind);
            assertTrue(result.getMessage().contains("The local model is loaded"), result.getMessage());
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testConnectionDoesNotTreatAMissingLocalModelAsAnError(JenkinsRule jenkins) throws Exception {
        HttpServer server = BackendProcessTest.startServer("{\"status\":\"healthy\",\"llm_available\":false}");
        try {
            FormValidation result = testConnection(BackendProcessTest.urlOf(server));

            assertEquals(FormValidation.Kind.OK, result.kind);
            assertTrue(result.getMessage().contains("hosted provider"), result.getMessage());
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testConnectionReportsAnotherService(JenkinsRule jenkins) throws Exception {
        HttpServer server = BackendProcessTest.startServer("<html>Some other app</html>");
        try {
            FormValidation result = testConnection(BackendProcessTest.urlOf(server));

            assertEquals(FormValidation.Kind.ERROR, result.kind);
            assertTrue(result.getMessage().contains("Something is using"), result.getMessage());
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testConnectionReportsWhenNothingAnswers(JenkinsRule jenkins) throws Exception {
        FormValidation result = testConnection(BackendProcessTest.freeUrl());

        assertEquals(FormValidation.Kind.ERROR, result.kind);
        assertTrue(result.getMessage().contains("Nothing answers"), result.getMessage());
    }

    @Test
    void testConnectionRejectsInvalidUrls(JenkinsRule jenkins) {
        assertEquals(FormValidation.Kind.ERROR, testConnection("file:///etc/passwd").kind);
        assertEquals(FormValidation.Kind.ERROR, testConnection("http://user:secret@localhost:8000").kind);
        assertEquals(FormValidation.Kind.ERROR, testConnection("not a url").kind);
    }

    @Test
    void testConnectionRequiresAdministerPermission(JenkinsRule jenkins) {
        jenkins.jenkins.setSecurityRealm(jenkins.createDummySecurityRealm());
        jenkins.jenkins.setAuthorizationStrategy(new MockAuthorizationStrategy()
                .grant(Jenkins.READ, Jenkins.MANAGE)
                .everywhere()
                .to("manager"));

        try (ACLContext ignored = ACL.as2(User.getById("manager", true).impersonate2())) {
            assertThrows(AccessDeniedException3.class, () -> testConnection("http://localhost:8000"));
        }
    }

    @Test
    void testConnectionOnlyAcceptsPostRequests(JenkinsRule jenkins) throws Exception {
        try (JenkinsRule.WebClient client = jenkins.createWebClient().withThrowExceptionOnFailingStatusCode(false)) {
            URL url = new URL(
                    jenkins.getURL(),
                    BackendConfiguration.get().getDescriptorUrl() + "/testConnection?backendUrl=http://localhost:1");

            assertEquals(404, client.getPage(url).getWebResponse().getStatusCode());
            assertEquals(
                    200,
                    client.getPage(client.addCrumb(new WebRequest(url, HttpMethod.POST)))
                            .getWebResponse()
                            .getStatusCode());
        }
    }

    private static FormValidation testConnection(String url) {
        return BackendConfiguration.get().doTestConnection(url);
    }

    private static HtmlForm settingsForm(JenkinsRule jenkins) throws Exception {
        return jenkins.createWebClient().goTo("configure").getFormByName("config");
    }

    private static HtmlRadioButtonInput radio(HtmlForm form, String value) {
        return form.getRadioButtonsByName("backendLocation").stream()
                .filter(button -> value.equals(button.getValueAttribute()))
                .findFirst()
                .orElseThrow();
    }

    static void save(String backendUrl, boolean autoStart, String directory) throws Descriptor.FormException {
        JSONObject location = new JSONObject()
                .element("value", autoStart ? "local" : "external")
                .element("backendUrl", backendUrl);
        if (autoStart) {
            location.element("backendDirectory", directory);
        }
        BackendConfiguration.get()
                .configure((StaplerRequest2) null, new JSONObject().element("backendLocation", location));
    }
}
