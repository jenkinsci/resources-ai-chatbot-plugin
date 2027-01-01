declare const __VITE_API_BASE_URL__: string | undefined;

export const DEFAULT_API_BASE_URL = "http://localhost:8000";

const removeTrailingSlashes = (value: string): string =>
  value.replace(/\/+$/, "");

export const resolveApiBaseUrl = (
  runtimeApiBaseUrl?: string,
  viteApiBaseUrl?: string,
): string => {
  const configuredUrl = runtimeApiBaseUrl?.trim() || viteApiBaseUrl?.trim();
  return removeTrailingSlashes(configuredUrl || DEFAULT_API_BASE_URL);
};

const runtimeApiBaseUrl =
  document.getElementById("chatbot-root")?.dataset.apiBaseUrl;

export const API_BASE_URL = resolveApiBaseUrl(
  runtimeApiBaseUrl,
  typeof __VITE_API_BASE_URL__ === "undefined"
    ? undefined
    : __VITE_API_BASE_URL__,
);

const runtimeStaticBaseUrl =
  document.getElementById("chatbot-root")?.dataset.staticBase;

export const STATIC_BASE_URL = (runtimeStaticBaseUrl || "").replace(/\/+$/, "");
export const CHATBOT_API_TIMEOUTS_MS = {
  CREATE_SESSION: 3000,
  DELETE_SESSION: 3000,
  CANCEL_MESSAGE: 3000,
  FETCH_HISTORY: 5000,
  PREVIEW_LOG: 15000,
  GENERATE_MESSAGE: 300000,
};
