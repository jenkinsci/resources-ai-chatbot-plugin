// Jenkins configuration interface
interface JenkinsConfig {
  rootURL: string;
  apiBaseURL: string;
  wsBaseURL?: string;
  crumb: string;
  crumbValue: string;
}

// Type assertion for window.jenkinsConfig
declare global {
  interface Window {
    jenkinsConfig?: JenkinsConfig;
  }
}

const toWebSocketBaseUrl = (httpUrl: string): string => {
  if (httpUrl.startsWith("https://")) {
    return `wss://${httpUrl.slice("https://".length)}`;
  }
  if (httpUrl.startsWith("http://")) {
    return `ws://${httpUrl.slice("http://".length)}`;
  }
  return httpUrl;
};

// Read configuration from Jenkins-injected window.jenkinsConfig
// Falls back to localhost for development
export const API_BASE_URL =
  window.jenkinsConfig?.apiBaseURL || "http://localhost:8000";

// Direct backend WebSocket base URL for ticket-authenticated streaming (Issue #167).
// Never routes WebSocket upgrades through the Java HTTP Gatekeeper proxy.
export const WS_BASE_URL =
  window.jenkinsConfig?.wsBaseURL || toWebSocketBaseUrl(API_BASE_URL);

export const JENKINS_CRUMB_FIELD = window.jenkinsConfig?.crumb || "";

export const JENKINS_CRUMB_VALUE = window.jenkinsConfig?.crumbValue || "";

export const JENKINS_ROOT_URL = window.jenkinsConfig?.rootURL || "";

export const CHATBOT_API_TIMEOUTS_MS = {
  CREATE_SESSION: 3000,
  DELETE_SESSION: 3000,
  GENERATE_MESSAGE: 300000,
};
