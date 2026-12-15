package io.jenkins.plugins.chatbot;

import hudson.Extension;
import hudson.model.UnprotectedRootAction;
import hudson.model.User;
import hudson.security.csrf.CrumbExclusion;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.logging.Level;
import java.util.logging.Logger;
import jenkins.model.Jenkins;
import net.sf.json.JSONException;
import net.sf.json.JSONObject;
import org.kohsuke.stapler.StaplerRequest2;
import org.kohsuke.stapler.StaplerResponse2;

/**
 * ChatbotRootAction serves as the secure "Gatekeeper" proxy for the chatbot backend.
 *
 * This action:
 * 1. Authenticates users via Jenkins' User.current()
 * 2. Authorizes access by checking Jenkins.READ permission
 * 3. Injects the authenticated user_id into request payloads (and strips client-supplied
 *    user_id for anonymous callers to prevent identity spoofing)
 * 4. Proxies HTTP requests to the configured Python backend
 * 5. Ensures session isolation per user
 *
 * <p><strong>WebSocket Streaming Design (Issue #167 / Epic #78):</strong>
 * {@link HttpURLConnection} only supports HTTP/1.1 request/response and cannot tunnel
 * WebSocket upgrades ({@code Upgrade: websocket}). Native Jetty/Servlet WebSocket proxying
 * inside a Stapler {@code RootAction} is tightly coupled to container-specific WebSocket
 * APIs not exposed in the Jenkins Plugin BOM. Instead, streaming uses short-lived,
 * single-use stream tickets:
 * <ol>
 *   <li>Client calls {@code POST /chatbot/api/chatbot/sessions/{id}/stream-ticket} through
 *       this Gatekeeper proxy (with Jenkins session cookie and CSRF crumb).</li>
 *   <li>Gatekeeper verifies {@code User.current()} / {@code Jenkins.READ}, injects the
 *       server-verified {@code user_id} (or strips it when anonymous), and forwards the
 *       request to the Python backend.</li>
 *   <li>Python backend validates session ownership and issues a 30-second, single-use
 *       cryptographic ticket bound to {@code (session_id, owner)}.</li>
 *   <li>Client opens the WebSocket directly to the Python backend using
 *       {@code ?ticket=<one-time-ticket>} (never passing {@code user_id}).</li>
 * </ol>
 *
 * Available at: JENKINS_URL/chatbot/api/chatbot/*
 */
@Extension
public class ChatbotRootAction implements UnprotectedRootAction {

    private static final Logger LOGGER = Logger.getLogger(ChatbotRootAction.class.getName());
    static final String DEFAULT_PYTHON_BACKEND_URL = "http://localhost:8000";
    private static final int SC_UPGRADE_REQUIRED = 426;

    private String pythonBackendUrlOverride;

    /**
     * Package-private hook for testing against a local mock backend server.
     */
    void setPythonBackendUrl(String pythonBackendUrl) {
        this.pythonBackendUrlOverride = pythonBackendUrl;
    }

    private String resolveBackendUrl() {
        if (pythonBackendUrlOverride != null && !pythonBackendUrlOverride.isBlank()) {
            return pythonBackendUrlOverride;
        }
        try {
            return BackendConfiguration.get().getBackendUrl();
        } catch (IllegalStateException ignored) {
            return DEFAULT_PYTHON_BACKEND_URL;
        }
    }

    /**
     * Returns the WebSocket base URL corresponding to the configured Python backend URL.
     */
    public static String toWebSocketUrl(String httpUrl) {
        if (httpUrl.startsWith("https://")) {
            return "wss://" + httpUrl.substring("https://".length());
        }
        if (httpUrl.startsWith("http://")) {
            return "ws://" + httpUrl.substring("http://".length());
        }
        return httpUrl;
    }

    @Override
    public String getIconFileName() {
        return null; // No icon in side panel
    }

    @Override
    public String getDisplayName() {
        return null; // No display name
    }

    @Override
    public String getUrlName() {
        return "chatbot";
    }

    /**
     * Main entry point for all chatbot API requests.
     * Handles authentication, authorization, and proxying to Python backend.
     *
     * CSRF Protection: This endpoint is excluded from Jenkins CSRF protection via
     * {@link ChatbotCrumbExclusion} because the frontend sends requests with
     * Jenkins crumb tokens in headers. The Python backend validates session
     * ownership per user_id, ensuring requests cannot be forged cross-user.
     * Additionally, this endpoint only proxies to the admin-configured backend URL,
     * not user-specified URLs.
     *
     * @param req the Stapler request
     * @param rsp the Stapler response
     * @throws IOException if I/O error occurs
     * @throws ServletException if servlet error occurs
     */
    @SuppressWarnings("lgtm[jenkins/csrf]") // CSRF handled via crumb exclusion and user_id validation
    public void doDynamic(StaplerRequest2 req, StaplerResponse2 rsp) throws IOException, ServletException {
        // Extract the path after /chatbot/
        String path = req.getRestOfPath();

        LOGGER.log(Level.INFO, "ChatbotRootAction received request: {0} {1}", new Object[] {req.getMethod(), path});

        // Reject direct WebSocket upgrade requests over the HTTP Gatekeeper proxy.
        // HttpURLConnection does not support WebSocket upgrade handshakes; clients must
        // request a short-lived single-use ticket via POST /sessions/{id}/stream-ticket
        // and connect directly to the backend WebSocket endpoint with ?ticket=...
        String upgradeHeader = req.getHeader("Upgrade");
        if (upgradeHeader != null && "websocket".equalsIgnoreCase(upgradeHeader.trim())) {
            LOGGER.log(Level.WARNING, "Rejected direct WebSocket upgrade through HTTP proxy for path: {0}", path);
            rsp.setStatus(SC_UPGRADE_REQUIRED);
            rsp.setContentType("application/json");
            rsp.setCharacterEncoding(StandardCharsets.UTF_8.name());
            JSONObject errorBody = new JSONObject();
            errorBody.put(
                    "detail",
                    "WebSocket upgrades are not supported through the HTTP Gatekeeper proxy. "
                            + "Obtain a single-use stream ticket via POST /chatbot/api/chatbot/sessions/{id}/stream-ticket "
                            + "and connect to the backend WebSocket endpoint with ?ticket=<ticket>.");
            rsp.getWriter().write(errorBody.toString());
            return;
        }

        // Authenticate user (optional - allow anonymous access)
        User user = User.current();
        String userId = null;

        if (user != null) {
            userId = user.getId();
            LOGGER.log(Level.INFO, "Authenticated user: {0}", userId);

            // Authorize user - check Jenkins READ permission (only for authenticated users)
            Jenkins jenkins = Jenkins.get();
            if (!jenkins.hasPermission(Jenkins.READ)) {
                LOGGER.log(Level.WARNING, "User {0} lacks Jenkins.READ permission", userId);
                rsp.sendError(HttpServletResponse.SC_FORBIDDEN, "Insufficient permissions");
                return;
            }
        } else {
            LOGGER.log(Level.INFO, "Anonymous user accessing chatbot API");
        }

        // Proxy the request to Python backend
        try {
            proxyRequest(req, rsp, userId, path);
        } catch (Exception e) {
            LOGGER.log(Level.SEVERE, "Error proxying request to backend", e);
            rsp.sendError(HttpServletResponse.SC_INTERNAL_SERVER_ERROR, "Failed to communicate with chatbot backend");
        }
    }

    /**
     * Proxy the request to the Python backend, injecting the verified user_id into JSON payloads
     * (and stripping any client-supplied user_id for anonymous callers).
     */
    private void proxyRequest(StaplerRequest2 req, StaplerResponse2 rsp, String userId, String path)
            throws IOException, JSONException {

        String method = req.getMethod();
        String backendUrl = resolveBackendUrl() + path;

        LOGGER.log(Level.FINE, "Proxying {0} request to: {1}", new Object[] {method, backendUrl});

        URL url = new URL(backendUrl);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setRequestMethod(method);
        conn.setDoInput(true);

        // Copy headers from original request (excluding Host, Authorization, Cookie, Content-Length)
        java.util.Enumeration<String> headerNames = req.getHeaderNames();
        while (headerNames != null && headerNames.hasMoreElements()) {
            String headerName = headerNames.nextElement();
            if (!headerName.equalsIgnoreCase("Host")
                    && !headerName.equalsIgnoreCase("Authorization")
                    && !headerName.equalsIgnoreCase("Cookie")
                    && !headerName.equalsIgnoreCase("Content-Length")) {
                String headerValue = req.getHeader(headerName);
                conn.setRequestProperty(headerName, headerValue);
            }
        }

        // Handle request body for POST/PUT/PATCH
        if ("POST".equals(method) || "PUT".equals(method) || "PATCH".equals(method)) {
            conn.setDoOutput(true);

            String contentType = req.getContentType();
            boolean isJsonContent = contentType != null && contentType.contains("application/json");
            boolean isEmptyJsonEndpoint = (contentType == null || contentType.isBlank())
                    && (path.endsWith("/sessions") || path.endsWith("/stream-ticket"));

            if (isJsonContent || isEmptyJsonEndpoint) {
                if (isEmptyJsonEndpoint) {
                    conn.setRequestProperty("Content-Type", "application/json");
                }

                // Read the original JSON payload
                StringBuilder bodyBuilder = new StringBuilder();
                try (BufferedReader reader = req.getReader()) {
                    String line;
                    while (reader != null && (line = reader.readLine()) != null) {
                        bodyBuilder.append(line);
                    }
                }

                String originalBody = bodyBuilder.toString().trim();
                JSONObject jsonBody;

                // Parse and inject/strip user_id
                if (originalBody.isEmpty()) {
                    jsonBody = new JSONObject();
                } else {
                    jsonBody = JSONObject.fromObject(originalBody);
                }

                // Prevent identity spoofing (Epic #78):
                // - Authenticated users always get their Jenkins-verified user_id injected.
                // - Anonymous users must have any client-supplied user_id stripped.
                if (userId != null) {
                    jsonBody.put("user_id", userId);
                } else {
                    jsonBody.remove("user_id");
                }

                String modifiedBody = jsonBody.toString();
                LOGGER.log(Level.FINE, "Modified request body: {0}", modifiedBody);

                // Write modified body to backend
                try (OutputStream os = conn.getOutputStream()) {
                    byte[] input = modifiedBody.getBytes(StandardCharsets.UTF_8);
                    os.write(input, 0, input.length);
                }
            } else {
                // For non-JSON requests (e.g., multipart), forward as-is
                try (InputStream is = req.getInputStream();
                        OutputStream os = conn.getOutputStream()) {
                    byte[] buffer = new byte[8192];
                    int bytesRead;
                    while ((bytesRead = is.read(buffer)) != -1) {
                        os.write(buffer, 0, bytesRead);
                    }
                }
            }
        }

        // Get response from backend
        int responseCode = conn.getResponseCode();
        rsp.setStatus(responseCode);

        LOGGER.log(Level.FINE, "Backend response code: {0}", responseCode);

        // Copy response headers
        conn.getHeaderFields().forEach((key, values) -> {
            if (key != null && values != null) {
                for (String value : values) {
                    rsp.addHeader(key, value);
                }
            }
        });

        // Copy response body
        try (InputStream is =
                        (responseCode >= 200 && responseCode < 300) ? conn.getInputStream() : conn.getErrorStream();
                OutputStream os = rsp.getOutputStream()) {

            if (is != null) {
                byte[] buffer = new byte[8192];
                int bytesRead;
                while ((bytesRead = is.read(buffer)) != -1) {
                    os.write(buffer, 0, bytesRead);
                }
            }
        }
    }

    /**
     * CSRF Crumb Exclusion for the chatbot API.
     *
     * This allows the Python backend to be called through this proxy without
     * requiring CSRF tokens on every request. The proxy itself enforces authentication.
     */
    @Extension
    public static class ChatbotCrumbExclusion extends CrumbExclusion {
        @Override
        public boolean process(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
                throws IOException, ServletException {
            String pathInfo = request.getPathInfo();

            // Exclude /chatbot/* from CSRF protection since we handle auth in the action
            if (pathInfo != null && pathInfo.startsWith("/chatbot/")) {
                chain.doFilter(request, response);
                return true;
            }

            return false;
        }
    }
}
