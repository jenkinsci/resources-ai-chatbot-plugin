package io.jenkins.plugins.chatbot;

import static org.junit.Assert.*;

import com.sun.net.httpserver.HttpServer;
import hudson.model.User;
import hudson.security.ACL;
import hudson.security.ACLContext;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.PrintWriter;
import java.io.StringReader;
import java.io.StringWriter;
import java.lang.reflect.Proxy;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import javax.servlet.ServletOutputStream;
import javax.servlet.WriteListener;
import jenkins.model.Jenkins;
import org.json.JSONObject;
import org.junit.Rule;
import org.junit.Test;
import org.jvnet.hudson.test.JenkinsRule;
import org.jvnet.hudson.test.MockAuthorizationStrategy;
import org.kohsuke.stapler.StaplerRequest;
import org.kohsuke.stapler.StaplerResponse;

/**
 * Unit tests for ChatbotRootAction authentication, authorization, and
 * Issue #167 WebSocket stream-ticket Gatekeeper behavior.
 */
public class ChatbotRootActionTest {

    @Rule
    public JenkinsRule jenkins = new JenkinsRule();

    @Test
    public void testGetUrlName() {
        ChatbotRootAction action = new ChatbotRootAction();
        assertEquals("chatbot", action.getUrlName());
    }

    @Test
    public void testNoIconInSidePanel() {
        ChatbotRootAction action = new ChatbotRootAction();
        assertNull(action.getIconFileName());
    }

    @Test
    public void testNoDisplayName() {
        ChatbotRootAction action = new ChatbotRootAction();
        assertNull(action.getDisplayName());
    }

    @Test
    public void testToWebSocketUrl() {
        assertEquals("ws://localhost:8000", ChatbotRootAction.toWebSocketUrl("http://localhost:8000"));
        assertEquals("wss://chatbot.example.com", ChatbotRootAction.toWebSocketUrl("https://chatbot.example.com"));
    }

    @Test
    public void testAuthenticationRequired() throws Exception {
        // Set up Jenkins with authentication
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());

        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        authStrategy.grant(Jenkins.READ).everywhere().to("authenticated");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        // This test verifies the action exists and can be instantiated
        ChatbotRootAction action =
                jenkins.getInstance().getExtensionList(ChatbotRootAction.class).get(0);
        assertNotNull("ChatbotRootAction should be registered", action);
        assertEquals("chatbot", action.getUrlName());
    }

    @Test
    public void testCrumbExclusionForChatbotPath() {
        ChatbotRootAction.ChatbotCrumbExclusion exclusion = new ChatbotRootAction.ChatbotCrumbExclusion();
        assertNotNull("CrumbExclusion should be instantiated", exclusion);
    }

    @Test
    public void testDirectWebSocketUpgradeRejectedWith426() throws Exception {
        ChatbotRootAction action = new ChatbotRootAction();
        action.setPythonBackendUrl("http://127.0.0.1:1");
        Map<String, String> headers = new HashMap<>();
        headers.put("Upgrade", "websocket");
        headers.put("Connection", "Upgrade");

        StaplerRequest req = createMockRequest("GET", "/api/chatbot/sessions/s1/stream", null, "", headers);
        ResponseCapture capture = new ResponseCapture();

        action.doDynamic(req, capture.asStaplerResponse());

        assertEquals(426, capture.status);
        String body = capture.getBodyAsString();
        assertTrue("Expected error body mentioning stream-ticket, got: " + body, body.contains("stream-ticket"));
    }

    @Test
    public void testStreamTicketInjectsVerifiedUserIdAndOverridesSpoofedUserId() throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        authStrategy.grant(Jenkins.READ).everywhere().to("alice");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        AtomicReference<String> receivedBody = new AtomicReference<>();
        HttpServer server = startMockBackend(receivedBody, 200, "{\"ticket\":\"t-alice\",\"expires_in\":30}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            User alice = User.getById("alice", true);
            assertNotNull(alice);

            Map<String, String> headers = new HashMap<>();
            headers.put("Content-Type", "application/json");
            // Client attempts to spoof bob's user_id
            StaplerRequest req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/stream-ticket",
                    "application/json",
                    "{\"user_id\":\"bob\"}",
                    headers);
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(alice.impersonate2())) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(200, capture.status);
            assertNotNull(receivedBody.get());
            JSONObject forwarded = new JSONObject(receivedBody.get());
            assertEquals("alice", forwarded.getString("user_id"));

            JSONObject respJson = new JSONObject(capture.getBodyAsString());
            assertEquals("t-alice", respJson.getString("ticket"));
        } finally {
            server.stop(0);
        }
    }

    @Test
    public void testStreamTicketStripsSpoofedUserIdForAnonymousUser() throws Exception {
        AtomicReference<String> receivedBody = new AtomicReference<>();
        HttpServer server = startMockBackend(receivedBody, 200, "{\"ticket\":\"t-anon\",\"expires_in\":30}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            Map<String, String> headers = new HashMap<>();
            headers.put("Content-Type", "application/json");
            // Anonymous caller attempts to spoof admin's user_id
            StaplerRequest req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-anon/stream-ticket",
                    "application/json",
                    "{\"user_id\":\"admin\"}",
                    headers);
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(Jenkins.ANONYMOUS2)) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(200, capture.status);
            assertNotNull(receivedBody.get());
            JSONObject forwarded = new JSONObject(receivedBody.get());
            assertFalse("Anonymous request must not forward spoofed user_id", forwarded.has("user_id"));
        } finally {
            server.stop(0);
        }
    }

    @Test
    public void testStreamTicketForbiddenWithoutReadPermission() throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        // Grant READ only to alice, not bob
        authStrategy.grant(Jenkins.READ).everywhere().to("alice");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        AtomicInteger backendHits = new AtomicInteger(0);
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            backendHits.incrementAndGet();
            exchange.sendResponseHeaders(200, -1);
            exchange.close();
        });
        server.start();

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            User bob = User.getById("bob", true);
            assertNotNull(bob);

            StaplerRequest req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/stream-ticket",
                    "application/json",
                    "{}",
                    Collections.singletonMap("Content-Type", "application/json"));
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(bob.impersonate2())) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(403, capture.status);
            assertEquals("Backend should not be called for unauthorized user", 0, backendHits.get());
        } finally {
            server.stop(0);
        }
    }

    private static HttpServer startMockBackend(
            AtomicReference<String> receivedBody, int statusCode, String responseJson) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            byte[] reqBytes = exchange.getRequestBody().readAllBytes();
            receivedBody.set(new String(reqBytes, StandardCharsets.UTF_8));
            byte[] respBytes = responseJson.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(statusCode, respBytes.length);
            try (OutputStream os = exchange.getResponseBody()) {
                os.write(respBytes);
            }
        });
        server.start();
        return server;
    }

    private static StaplerRequest createMockRequest(
            String method, String restOfPath, String contentType, String body, Map<String, String> headers) {
        return (StaplerRequest) Proxy.newProxyInstance(
                ChatbotRootActionTest.class.getClassLoader(),
                new Class<?>[] {StaplerRequest.class},
                (proxy, m, args) -> {
                    switch (m.getName()) {
                        case "getMethod":
                            return method;
                        case "getRestOfPath":
                            return restOfPath;
                        case "getContentType":
                            return contentType;
                        case "getHeader":
                            String name = (String) args[0];
                            for (Map.Entry<String, String> entry : headers.entrySet()) {
                                if (entry.getKey().equalsIgnoreCase(name)) {
                                    return entry.getValue();
                                }
                            }
                            return null;
                        case "getHeaderNames":
                            return Collections.enumeration(headers.keySet());
                        case "getReader":
                            return new BufferedReader(new StringReader(body));
                        default:
                            return null;
                    }
                });
    }

    private static final class ResponseCapture {
        int status = 200;
        final ByteArrayOutputStream outputStream = new ByteArrayOutputStream();
        final StringWriter writerBuffer = new StringWriter();
        final PrintWriter writer = new PrintWriter(writerBuffer);

        String getBodyAsString() {
            writer.flush();
            String written = writerBuffer.toString();
            if (!written.isEmpty()) {
                return written;
            }
            return outputStream.toString(StandardCharsets.UTF_8);
        }

        StaplerResponse asStaplerResponse() {
            ServletOutputStream servletOut = new ServletOutputStream() {
                @Override
                public boolean isReady() {
                    return true;
                }

                @Override
                public void setWriteListener(WriteListener writeListener) {}

                @Override
                public void write(int b) {
                    outputStream.write(b);
                }
            };

            return (StaplerResponse) Proxy.newProxyInstance(
                    ChatbotRootActionTest.class.getClassLoader(),
                    new Class<?>[] {StaplerResponse.class},
                    (proxy, m, args) -> {
                        switch (m.getName()) {
                            case "setStatus":
                                status = (Integer) args[0];
                                return null;
                            case "sendError":
                                status = (Integer) args[0];
                                return null;
                            case "getOutputStream":
                                return servletOut;
                            case "getWriter":
                                return writer;
                            case "addHeader":
                            case "setHeader":
                            case "setContentType":
                            case "setCharacterEncoding":
                                return null;
                            default:
                                return null;
                        }
                    });
        }
    }
}
