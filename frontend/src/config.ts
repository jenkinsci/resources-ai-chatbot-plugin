declare const __VITE_API_BASE_URL__: string | undefined;

// Jenkins configuration interface
interface JenkinsConfig {
  rootURL: string;
  apiBaseURL: string;
  wsBaseURL?: string;
  crumb: string;
  crumbValue: string;
}

declare global {
  interface Window {
    jenkinsConfig?: JenkinsConfig;
  }
}

export const DEFAULT_API_BASE_URL = "http://localhost:8000";

const removeTrailingSlashes = (value: string): string =>
  value.replace(/\/+$/, "");

const toWebSocketBaseUrl = (httpUrl: string): string => {
  if (httpUrl.startsWith("https://")) {
    return `wss://${httpUrl.slice("https://".length)}`;
  }
  if (httpUrl.startsWith("http://")) {
    return `ws://${httpUrl.slice("http://".length)}`;
  }
  return httpUrl;
};

export const resolveApiBaseUrl = (
  runtimeApiBaseUrl?: string,
  viteApiBaseUrl?: string,
): string => {
  const configuredUrl = runtimeApiBaseUrl?.trim() || viteApiBaseUrl?.trim();
  return removeTrailingSlashes(configuredUrl || DEFAULT_API_BASE_URL);
};

const runtimeApiBaseUrl =
  window.jenkinsConfig?.apiBaseURL ||
  document.getElementById("chatbot-root")?.dataset.apiBaseUrl;

export const API_BASE_URL = resolveApiBaseUrl(
  runtimeApiBaseUrl,
  typeof __VITE_API_BASE_URL__ === "undefined"
    ? undefined
    : __VITE_API_BASE_URL__,
);

const runtimeWsBaseUrl =
  window.jenkinsConfig?.wsBaseURL ||
  document.getElementById("chatbot-root")?.dataset.wsBaseUrl;

// Direct backend WebSocket base URL for ticket-authenticated streaming (Issue #167).
// Never routes WebSocket upgrades through the Java HTTP Gatekeeper proxy.
export const WS_BASE_URL = removeTrailingSlashes(
  runtimeWsBaseUrl?.trim() || toWebSocketBaseUrl(API_BASE_URL),
);

const runtimeStaticBaseUrl =
  document.getElementById("chatbot-root")?.dataset.staticBase;

export const STATIC_BASE_URL = removeTrailingSlashes(
  runtimeStaticBaseUrl || "",
);

export const JENKINS_CRUMB_FIELD = window.jenkinsConfig?.crumb || "";

export const JENKINS_CRUMB_VALUE = window.jenkinsConfig?.crumbValue || "";

export const JENKINS_ROOT_URL = window.jenkinsConfig?.rootURL || "";

export const CHATBOT_API_TIMEOUTS_MS = {
  CREATE_SESSION: 3000,
  DELETE_SESSION: 3000,
  GENERATE_MESSAGE: 300000,
};
