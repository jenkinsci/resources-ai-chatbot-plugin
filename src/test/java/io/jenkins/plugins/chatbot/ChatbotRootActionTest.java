package io.jenkins.plugins.chatbot;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import hudson.model.UnprotectedRootAction;
import hudson.model.User;
import hudson.security.ACL;
import hudson.security.ACLContext;
import hudson.security.csrf.CrumbExclusion;
import jakarta.servlet.ReadListener;
import jakarta.servlet.ServletInputStream;
import jakarta.servlet.ServletOutputStream;
import jakarta.servlet.WriteListener;
import java.io.BufferedReader;
import java.io.ByteArrayInputStream;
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
import jenkins.model.Jenkins;
import net.sf.json.JSONObject;
import org.junit.jupiter.api.Test;
import org.jvnet.hudson.test.JenkinsRule;
import org.jvnet.hudson.test.MockAuthorizationStrategy;
import org.jvnet.hudson.test.junit.jupiter.WithJenkins;
import org.kohsuke.stapler.StaplerRequest2;
import org.kohsuke.stapler.StaplerResponse2;

/**
 * Unit tests for ChatbotRootAction authentication, authorization, CSRF enforcement,
 * X-Jenkins-User-Id header injection/stripping, and Issue #167 stream-ticket Gatekeeper behavior.
 */
@WithJenkins
class ChatbotRootActionTest {

    @Test
    void testGetUrlName(JenkinsRule jenkins) {
        ChatbotRootAction action = new ChatbotRootAction();
        assertEquals("chatbot", action.getUrlName());
    }

    @Test
    void testNoIconInSidePanel(JenkinsRule jenkins) {
        ChatbotRootAction action = new ChatbotRootAction();
        assertNull(action.getIconFileName());
    }

    @Test
    void testNoDisplayName(JenkinsRule jenkins) {
        ChatbotRootAction action = new ChatbotRootAction();
        assertNull(action.getDisplayName());
    }

    @Test
    void testToWebSocketUrl(JenkinsRule jenkins) {
        assertEquals("ws://localhost:8000", ChatbotRootAction.toWebSocketUrl("http://localhost:8000"));
        assertEquals("wss://chatbot.example.com", ChatbotRootAction.toWebSocketUrl("https://chatbot.example.com"));
    }

    @Test
    void testIsProtectedRootActionWithoutBlanketCrumbExclusion(JenkinsRule jenkins) {
        ChatbotRootAction action =
                jenkins.getInstance().getExtensionList(ChatbotRootAction.class).get(0);
        assertNotNull(action, "ChatbotRootAction should be registered");
        assertEquals("chatbot", action.getUrlName());
        assertFalse(
                action instanceof UnprotectedRootAction,
                "ChatbotRootAction must not bypass Jenkins.READ via UnprotectedRootAction");

        for (CrumbExclusion exclusion : jenkins.getInstance().getExtensionList(CrumbExclusion.class)) {
            assertFalse(
                    exclusion.getClass().getName().contains("Chatbot"),
                    "Chatbot must not register a blanket CrumbExclusion");
        }
    }

    @Test
    void testDirectWebSocketUpgradeRejectedWith426(JenkinsRule jenkins) throws Exception {
        ChatbotRootAction action = new ChatbotRootAction();
        action.setPythonBackendUrl("http://127.0.0.1:1");
        Map<String, String> headers = new HashMap<>();
        headers.put("Upgrade", "websocket");
        headers.put("Connection", "Upgrade");

        StaplerRequest2 req = createMockRequest("GET", "/api/chatbot/sessions/s1/stream", null, null, "", headers);
        ResponseCapture capture = new ResponseCapture();

        action.doDynamic(req, capture.asStaplerResponse());

        assertEquals(426, capture.status);
        String body = capture.getBodyAsString();
        assertTrue(body.contains("stream-ticket"), "Expected error body mentioning stream-ticket, got: " + body);
    }

    @Test
    void testAuthenticatedCallerOverwritesSpoofedIdentityHeaderAndJsonBody(JenkinsRule jenkins) throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        authStrategy.grant(Jenkins.READ).everywhere().to("alice");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        BackendCapture backendCapture = new BackendCapture();
        HttpServer server = startMockBackend(backendCapture, 200, "{\"ticket\":\"t-alice\",\"expires_in\":30}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            User alice = User.getById("alice", true);
            assertNotNull(alice);

            Map<String, String> headers = new HashMap<>();
            headers.put("Content-Type", "application/json");
            headers.put(ChatbotRootAction.USER_ID_HEADER, "bob");
            StaplerRequest2 req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/stream-ticket",
                    null,
                    "application/json",
                    "{\"user_id\":\"bob\"}",
                    headers);
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(alice.impersonate2())) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(200, capture.status);
            assertEquals("alice", backendCapture.userIdHeader.get());
            JSONObject forwarded = JSONObject.fromObject(backendCapture.body.get());
            assertEquals("alice", forwarded.getString("user_id"));

            JSONObject respJson = JSONObject.fromObject(capture.getBodyAsString());
            assertEquals("t-alice", respJson.getString("ticket"));
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testAnonymousCallerWithReadPermissionHasSpoofedIdentityHeaderAndBodyStripped(JenkinsRule jenkins)
            throws Exception {
        // Default JenkinsRule has unsecured authorization (Jenkins.READ granted to anonymous)
        BackendCapture backendCapture = new BackendCapture();
        HttpServer server = startMockBackend(backendCapture, 200, "{\"ticket\":\"t-anon\",\"expires_in\":30}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            Map<String, String> headers = new HashMap<>();
            headers.put("Content-Type", "application/json");
            headers.put(ChatbotRootAction.USER_ID_HEADER, "admin");
            StaplerRequest2 req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-anon/stream-ticket",
                    null,
                    "application/json",
                    "{\"user_id\":\"admin\"}",
                    headers);
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(Jenkins.ANONYMOUS2)) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(200, capture.status);
            assertNull(
                    backendCapture.userIdHeader.get(),
                    "Anonymous request must not forward spoofed X-Jenkins-User-Id header");
            JSONObject forwarded = JSONObject.fromObject(backendCapture.body.get());
            assertFalse(forwarded.has("user_id"), "Anonymous request must not forward spoofed user_id in JSON body");
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testAnonymousCallerForbiddenWhenAnonymousReadIsNotGranted(JenkinsRule jenkins) throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        // Grant READ only to authenticated user alice, NOT to anonymous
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

            StaplerRequest2 req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/stream-ticket",
                    null,
                    "application/json",
                    "{}",
                    Collections.singletonMap("Content-Type", "application/json"));
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(Jenkins.ANONYMOUS2)) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(403, capture.status);
            assertEquals(0, backendHits.get(), "Backend must not be called when anonymous lacks Jenkins.READ");
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testAuthenticatedUserForbiddenWithoutReadPermission(JenkinsRule jenkins) throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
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

            StaplerRequest2 req = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/stream-ticket",
                    null,
                    "application/json",
                    "{}",
                    Collections.singletonMap("Content-Type", "application/json"));
            ResponseCapture capture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(bob.impersonate2())) {
                action.doDynamic(req, capture.asStaplerResponse());
            }

            assertEquals(403, capture.status);
            assertEquals(0, backendHits.get(), "Backend should not be called for unauthorized user");
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testMultipartUploadReceivesVerifiedIdentityHeaderForAuthenticatedAndStrippedForAnonymous(JenkinsRule jenkins)
            throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        authStrategy.grant(Jenkins.READ).everywhere().to("alice");
        authStrategy.grant(Jenkins.READ).everywhere().to("anonymous");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        BackendCapture backendCapture = new BackendCapture();
        HttpServer server = startMockBackend(backendCapture, 200, "{\"reply\":\"ok\"}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            String multipartType = "multipart/form-data; boundary=----Boundary123";
            String multipartBody = "------Boundary123\r\n"
                    + "Content-Disposition: form-data; name=\"user_id\"\r\n\r\n"
                    + "mallory\r\n"
                    + "------Boundary123--\r\n";

            // 1. Authenticated user alice: receives X-Jenkins-User-Id: alice
            User alice = User.getById("alice", true);
            assertNotNull(alice);
            Map<String, String> authHeaders = new HashMap<>();
            authHeaders.put("Content-Type", multipartType);
            authHeaders.put(ChatbotRootAction.USER_ID_HEADER, "mallory");
            StaplerRequest2 authReq = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-1/message/upload",
                    null,
                    multipartType,
                    multipartBody,
                    authHeaders);
            ResponseCapture authCapture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(alice.impersonate2())) {
                action.doDynamic(authReq, authCapture.asStaplerResponse());
            }

            assertEquals(200, authCapture.status);
            assertEquals("alice", backendCapture.userIdHeader.get());

            // 2. Anonymous caller: spoofed X-Jenkins-User-Id header is stripped
            backendCapture.reset();
            Map<String, String> anonHeaders = new HashMap<>();
            anonHeaders.put("Content-Type", multipartType);
            anonHeaders.put(ChatbotRootAction.USER_ID_HEADER, "alice");
            StaplerRequest2 anonReq = createMockRequest(
                    "POST",
                    "/api/chatbot/sessions/sess-anon/message/upload",
                    null,
                    multipartType,
                    multipartBody,
                    anonHeaders);
            ResponseCapture anonCapture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(Jenkins.ANONYMOUS2)) {
                action.doDynamic(anonReq, anonCapture.asStaplerResponse());
            }

            assertEquals(200, anonCapture.status);
            assertNull(backendCapture.userIdHeader.get(), "Anonymous multipart upload must not carry identity header");
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testDeleteReceivesVerifiedIdentityHeaderAndSanitizesQueryString(JenkinsRule jenkins) throws Exception {
        jenkins.getInstance().setSecurityRealm(jenkins.createDummySecurityRealm());
        MockAuthorizationStrategy authStrategy = new MockAuthorizationStrategy();
        authStrategy.grant(Jenkins.READ).everywhere().to("alice");
        authStrategy.grant(Jenkins.READ).everywhere().to("anonymous");
        jenkins.getInstance().setAuthorizationStrategy(authStrategy);

        BackendCapture backendCapture = new BackendCapture();
        HttpServer server = startMockBackend(backendCapture, 200, "{\"message\":\"deleted\"}");

        try {
            String backendUrl = "http://127.0.0.1:" + server.getAddress().getPort();
            ChatbotRootAction action = new ChatbotRootAction();
            action.setPythonBackendUrl(backendUrl);

            // 1. Authenticated DELETE: X-Jenkins-User-Id overwritten to alice, user_id query param stripped
            User alice = User.getById("alice", true);
            assertNotNull(alice);
            Map<String, String> authHeaders = new HashMap<>();
            authHeaders.put(ChatbotRootAction.USER_ID_HEADER, "mallory");
            StaplerRequest2 authReq = createMockRequest(
                    "DELETE", "/api/chatbot/sessions/sess-1", "reason=cleanup&user_id=mallory", null, "", authHeaders);
            ResponseCapture authCapture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(alice.impersonate2())) {
                action.doDynamic(authReq, authCapture.asStaplerResponse());
            }

            assertEquals(200, authCapture.status);
            assertEquals("alice", backendCapture.userIdHeader.get());
            assertEquals("reason=cleanup", backendCapture.queryString.get());

            // 2. Anonymous DELETE: spoofed X-Jenkins-User-Id stripped
            backendCapture.reset();
            Map<String, String> anonHeaders = new HashMap<>();
            anonHeaders.put(ChatbotRootAction.USER_ID_HEADER, "alice");
            StaplerRequest2 anonReq =
                    createMockRequest("DELETE", "/api/chatbot/sessions/sess-anon", null, null, "", anonHeaders);
            ResponseCapture anonCapture = new ResponseCapture();

            try (ACLContext ignored = ACL.as2(Jenkins.ANONYMOUS2)) {
                action.doDynamic(anonReq, anonCapture.asStaplerResponse());
            }

            assertEquals(200, anonCapture.status);
            assertNull(backendCapture.userIdHeader.get(), "Anonymous DELETE must not carry identity header");
        } finally {
            server.stop(0);
        }
    }

    @Test
    void testDisallowedHttpMethodRejectedWith405(JenkinsRule jenkins) throws Exception {
        ChatbotRootAction action = new ChatbotRootAction();
        action.setPythonBackendUrl("http://127.0.0.1:1");

        StaplerRequest2 putReq = createMockRequest(
                "PUT", "/api/chatbot/sessions/sess-1", null, "application/json", "{}", Collections.emptyMap());
        ResponseCapture putCapture = new ResponseCapture();
        action.doDynamic(putReq, putCapture.asStaplerResponse());
        assertEquals(405, putCapture.status);

        StaplerRequest2 patchReq = createMockRequest(
                "PATCH", "/api/chatbot/sessions/sess-1", null, "application/json", "{}", Collections.emptyMap());
        ResponseCapture patchCapture = new ResponseCapture();
        action.doDynamic(patchReq, patchCapture.asStaplerResponse());
        assertEquals(405, patchCapture.status);
    }

    @Test
    void testInvalidAndDisallowedPathsRejected(JenkinsRule jenkins) throws Exception {
        ChatbotRootAction action = new ChatbotRootAction();
        action.setPythonBackendUrl("http://127.0.0.1:1");

        StaplerRequest2 traversalReq =
                createMockRequest("GET", "/api/chatbot/sessions/../admin", null, null, "", Collections.emptyMap());
        ResponseCapture traversalCapture = new ResponseCapture();
        action.doDynamic(traversalReq, traversalCapture.asStaplerResponse());
        assertEquals(400, traversalCapture.status);

        StaplerRequest2 unknownPrefixReq =
                createMockRequest("GET", "/api/other/endpoint", null, null, "", Collections.emptyMap());
        ResponseCapture unknownCapture = new ResponseCapture();
        action.doDynamic(unknownPrefixReq, unknownCapture.asStaplerResponse());
        assertEquals(404, unknownCapture.status);
    }

    private static final class BackendCapture {
        final AtomicReference<String> body = new AtomicReference<>();
        final AtomicReference<String> userIdHeader = new AtomicReference<>();
        final AtomicReference<String> queryString = new AtomicReference<>();

        void reset() {
            body.set(null);
            userIdHeader.set(null);
            queryString.set(null);
        }
    }

    private static HttpServer startMockBackend(BackendCapture capture, int statusCode, String responseJson)
            throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            byte[] reqBytes = exchange.getRequestBody().readAllBytes();
            capture.body.set(new String(reqBytes, StandardCharsets.UTF_8));
            capture.userIdHeader.set(exchange.getRequestHeaders().getFirst(ChatbotRootAction.USER_ID_HEADER));
            capture.queryString.set(exchange.getRequestURI().getRawQuery());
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

    private static StaplerRequest2 createMockRequest(
            String method,
            String restOfPath,
            String queryString,
            String contentType,
            String body,
            Map<String, String> headers) {
        return (StaplerRequest2) Proxy.newProxyInstance(
                ChatbotRootActionTest.class.getClassLoader(),
                new Class<?>[] {StaplerRequest2.class},
                (proxy, m, args) -> {
                    switch (m.getName()) {
                        case "getMethod":
                            return method;
                        case "getRestOfPath":
                            return restOfPath;
                        case "getQueryString":
                            return queryString;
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
                        case "getInputStream":
                            ByteArrayInputStream bais = new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8));
                            return new ServletInputStream() {
                                @Override
                                public boolean isFinished() {
                                    return bais.available() == 0;
                                }

                                @Override
                                public boolean isReady() {
                                    return true;
                                }

                                @Override
                                public void setReadListener(ReadListener readListener) {}

                                @Override
                                public int read() {
                                    return bais.read();
                                }
                            };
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

        StaplerResponse2 asStaplerResponse() {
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

            return (StaplerResponse2) Proxy.newProxyInstance(
                    ChatbotRootActionTest.class.getClassLoader(),
                    new Class<?>[] {StaplerResponse2.class},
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
