package io.jenkins.plugins.chatbot;

import hudson.Extension;
import hudson.model.RootAction;
import hudson.model.User;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletResponse;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Set;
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
 * 1. Enforces Jenkins.READ permission for all callers (authenticated and anonymous alike;
 *    anonymous callers are only allowed when Jenkins itself grants Jenkins.READ to anonymous)
 * 2. Relies on Jenkins' built-in CSRF CrumbFilter for state-changing requests (no blanket
 *    CrumbExclusion)
 * 3. Strips any client-supplied X-Jenkins-User-Id header and injects the Jenkins-verified
 *    user ID header on all proxied requests (JSON, multipart upload, GET history, DELETE)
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
 *   <li>Gatekeeper verifies {@code Jenkins.READ} and {@code User.current()}, strips any
 *       client-supplied {@code X-Jenkins-User-Id} header, injects the verified user ID header
 *       for authenticated users, and forwards the request to the Python backend.</li>
 *   <li>Python backend validates session ownership and issues a 30-second, single-use
 *       cryptographic ticket bound to {@code (session_id, owner)}.</li>
 *   <li>Client opens the WebSocket directly to the Python backend using
 *       {@code ?ticket=<one-time-ticket>} (never passing {@code user_id}).</li>
 * </ol>
 *
 * Available at: JENKINS_URL/chatbot/api/chatbot/*
 */
@Extension
public class ChatbotRootAction implements RootAction {

    private static final Logger LOGGER = Logger.getLogger(ChatbotRootAction.class.getName());
    static final String DEFAULT_PYTHON_BACKEND_URL = "http://localhost:8000";
    public static final String USER_ID_HEADER = "X-Jenkins-User-Id";
    private static final int SC_UPGRADE_REQUIRED = 426;
    private static final Set<String> ALLOWED_METHODS = Set.of("GET", "POST", "DELETE");
    private static final String API_PREFIX = "/api/chatbot/";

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
     *
     * <p>Enforces {@code Jenkins.READ} for all callers (including anonymous), validates
     * an explicit HTTP method allowlist ({@code GET}, {@code POST}, {@code DELETE}) and
     * API path allowlist under {@code /api/chatbot/}, injects the trusted
     * {@code X-Jenkins-User-Id} header for authenticated users, and proxies requests to
     * the admin-configured Python backend.
     *
     * <p><strong>Note on {@code @RequirePOST}:</strong> {@code @RequirePOST} cannot be
     * placed directly on {@code doDynamic} because it must proxy read-only {@code GET}
     * endpoints (e.g. session history, providers, supported file extensions) and
     * {@code DELETE} endpoints (session deletion) in addition to {@code POST}. Jenkins'
     * standard CSRF {@code CrumbFilter} is actively enforced for state-changing requests
     * because the blanket {@code ChatbotCrumbExclusion} has been removed, and
     * {@code Jenkins.READ} is enforced on all callers before proxying.
     *
     * @param req the Stapler request
     * @param rsp the Stapler response
     * @throws IOException if I/O error occurs
     * @throws ServletException if servlet error occurs
     */
    public void doDynamic(StaplerRequest2 req, StaplerResponse2 rsp) throws IOException, ServletException {
        // Extract the path after /chatbot/
        String path = req.getRestOfPath();

        LOGGER.log(Level.INFO, "ChatbotRootAction received request: {0} {1}", new Object[] {req.getMethod(), path});

        // Enforce Jenkins.READ permission for ALL callers (authenticated and anonymous).
        // Anonymous users are only permitted when Jenkins itself grants Jenkins.READ to anonymous.
        User user = User.current();
        String userId = user != null ? user.getId() : null;

        Jenkins jenkins = Jenkins.get();
        if (!jenkins.hasPermission(Jenkins.READ)) {
            LOGGER.log(
                    Level.WARNING, "Caller {0} lacks Jenkins.READ permission", userId != null ? userId : "anonymous");
            rsp.sendError(HttpServletResponse.SC_FORBIDDEN, "Insufficient permissions");
            return;
        }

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

        // Enforce explicit HTTP method allowlist.
        String method = req.getMethod();
        String normalizedMethod = method != null ? method.toUpperCase(Locale.ROOT) : "";
        if (!ALLOWED_METHODS.contains(normalizedMethod)) {
            LOGGER.log(
                    Level.WARNING, "Rejected disallowed HTTP method: {0} for path: {1}", new Object[] {method, path});
            rsp.setHeader("Allow", "GET, POST, DELETE");
            rsp.sendError(HttpServletResponse.SC_METHOD_NOT_ALLOWED, "Method not allowed");
            return;
        }

        // Reject malformed or traversal-like paths before checking allowed API prefixes.
        if (hasInvalidPathChars(path)) {
            LOGGER.log(Level.WARNING, "Rejected malformed request path: {0}", path);
            rsp.sendError(HttpServletResponse.SC_BAD_REQUEST, "Invalid request path");
            return;
        }

        if (!isAllowedApiPath(path)) {
            LOGGER.log(Level.WARNING, "Rejected disallowed API path: {0}", path);
            rsp.sendError(HttpServletResponse.SC_NOT_FOUND, "Endpoint not found");
            return;
        }

        if (userId != null) {
            LOGGER.log(Level.INFO, "Authenticated user: {0}", userId);
        } else {
            LOGGER.log(Level.INFO, "Anonymous user accessing chatbot API (Jenkins.READ granted)");
        }

        // Proxy the request to Python backend
        try {
            proxyRequest(req, rsp, userId, path);
        } catch (Exception e) {
            LOGGER.log(Level.SEVERE, "Error proxying request to backend", e);
            rsp.sendError(HttpServletResponse.SC_INTERNAL_SERVER_ERROR, "Failed to communicate with chatbot backend");
        }
    }

    private static boolean hasInvalidPathChars(String path) {
        if (path == null || path.isEmpty() || !path.startsWith("/")) {
            return true;
        }
        String lower = path.toLowerCase(Locale.ROOT);
        return path.contains("..")
                || path.contains("\\")
                || path.contains("//")
                || lower.contains("%2e")
                || lower.contains("%2f")
                || lower.contains("%5c");
    }

    private static boolean isAllowedApiPath(String path) {
        if (!path.startsWith(API_PREFIX)) {
            return false;
        }
        return path.equals("/api/chatbot/sessions")
                || path.startsWith("/api/chatbot/sessions/")
                || path.startsWith("/api/chatbot/files/")
                || path.equals("/api/chatbot/providers")
                || path.equals("/api/chatbot/log-preview");
    }

    /**
     * Filter out any client-supplied user_id query parameter while preserving other query parameters.
     */
    private static String sanitizeQueryString(String queryString) {
        if (queryString == null || queryString.isEmpty()) {
            return "";
        }
        StringBuilder sanitized = new StringBuilder();
        for (String param : queryString.split("&")) {
            if (param.isEmpty()) {
                continue;
            }
            int eqIdx = param.indexOf('=');
            String key = eqIdx >= 0 ? param.substring(0, eqIdx) : param;
            if ("user_id".equalsIgnoreCase(key)) {
                continue;
            }
            if (sanitized.length() > 0) {
                sanitized.append('&');
            }
            sanitized.append(param);
        }
        return sanitized.toString();
    }

    /**
     * Proxy the request to the Python backend, stripping any client-supplied X-Jenkins-User-Id
     * header and injecting the verified user_id header on all requests (JSON, multipart, GET, DELETE).
     */
    private void proxyRequest(StaplerRequest2 req, StaplerResponse2 rsp, String userId, String path)
            throws IOException, JSONException {

        String method = req.getMethod();
        String sanitizedQuery = sanitizeQueryString(req.getQueryString());
        String backendUrl = resolveBackendUrl() + path + (sanitizedQuery.isEmpty() ? "" : "?" + sanitizedQuery);

        LOGGER.log(Level.FINE, "Proxying {0} request to: {1}", new Object[] {method, backendUrl});

        URL url = new URL(backendUrl);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setRequestMethod(method);
        conn.setDoInput(true);

        // Copy headers from original request, always stripping Host, Authorization,
        // Cookie, Content-Length, and any client-supplied X-Jenkins-User-Id header.
        java.util.Enumeration<String> headerNames = req.getHeaderNames();
        while (headerNames != null && headerNames.hasMoreElements()) {
            String headerName = headerNames.nextElement();
            if (!headerName.equalsIgnoreCase("Host")
                    && !headerName.equalsIgnoreCase("Authorization")
                    && !headerName.equalsIgnoreCase("Cookie")
                    && !headerName.equalsIgnoreCase("Content-Length")
                    && !headerName.equalsIgnoreCase(USER_ID_HEADER)) {
                String headerValue = req.getHeader(headerName);
                conn.setRequestProperty(headerName, headerValue);
            }
        }

        // Inject the server-verified identity header on ALL proxied requests (including
        // multipart uploads, GET history, DELETE, and JSON POSTs) for authenticated users.
        // Anonymous callers have no X-Jenkins-User-Id header.
        if (userId != null) {
            conn.setRequestProperty(USER_ID_HEADER, userId);
        }

        // Handle request body for POST
        if ("POST".equals(method)) {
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

                if (originalBody.isEmpty()) {
                    jsonBody = new JSONObject();
                } else {
                    jsonBody = JSONObject.fromObject(originalBody);
                }

                // Defense-in-depth: also overwrite/strip user_id in JSON bodies.
                if (userId != null) {
                    jsonBody.put("user_id", userId);
                } else {
                    jsonBody.remove("user_id");
                }

                String modifiedBody = jsonBody.toString();
                LOGGER.log(Level.FINE, "Modified request body: {0}", modifiedBody);

                try (OutputStream os = conn.getOutputStream()) {
                    byte[] input = modifiedBody.getBytes(StandardCharsets.UTF_8);
                    os.write(input, 0, input.length);
                }
            } else {
                // For non-JSON requests (e.g., multipart file uploads), forward body as-is;
                // trusted caller identity is carried via X-Jenkins-User-Id header.
                try (InputStream is = req.getInputStream();
                        OutputStream os = conn.getOutputStream()) {
                    byte[] buffer = new byte[8192];
                    int bytesRead;
                    while (is != null && (bytesRead = is.read(buffer)) != -1) {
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
}
