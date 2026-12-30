import { type Message, type FileAttachment } from "../model/Message";
import {
  HISTORY_ERROR,
  type HistoryError,
  type SessionHistory,
} from "../model/SessionHistory";
import { getChatbotText } from "../data/chatbotTexts";
import { v4 as uuidv4 } from "uuid";
import { CHATBOT_API_TIMEOUTS_MS, API_BASE_URL } from "../config";
import { callChatbotApi } from "../utils/callChatbotApi";

/**
 * Supported file extensions response from the backend.
 */
export interface SupportedExtensions {
  text: string[];
  image: string[];
  max_text_size_mb: number;
  max_image_size_mb: number;
}

interface LogPreviewResponse {
  preview: string;
}

/**
 * Result of the backend's best-effort structural checks.
 */
export interface PipelineValidationResponse {
  is_valid: boolean;
  pipeline_type: string;
  errors: string[];
  warnings: string[];
  suggestions: string[];
  stages: string[];
}

type PipelineValidationResult =
  PipelineValidationResponse | { maxLength: number } | null;

/**
 * Check Jenkinsfile structure and report the API's input limit when exceeded.
 *
 * @param pipelineContent - Full Jenkinsfile or pipeline code snippet
 * @returns Structured validation outcome
 */
export const validatePipeline = async (
  pipelineContent: string,
  signal?: AbortSignal,
): Promise<PipelineValidationResult> => {
  return await callChatbotApi<PipelineValidationResult>(
    "pipeline/validate",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pipeline_content: pipelineContent }),
      ...(signal && { signal }),
    },
    null,
    CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
    async (response) => {
      if (response.status !== 422) return null;

      const { detail } = await response.json();
      if (!Array.isArray(detail)) return null;
      const error = detail.find(
        (entry) =>
          entry?.type === "string_too_long" &&
          entry.loc?.[0] === "body" &&
          entry.loc?.[1] === "pipeline_content",
      );
      const maxLength = error?.ctx?.max_length;
      return Number.isSafeInteger(maxLength) && maxLength > 0
        ? { maxLength }
        : null;
    },
  );
};

/**
 * Extracts and sanitizes Jenkins console output for display before analysis.
 *
 * @param logText - Raw Jenkins console output
 * @returns A sanitized relevant log excerpt, or an empty string on failure
 */
export const fetchLogPreview = async (logText: string): Promise<string> => {
  const data = await callChatbotApi<LogPreviewResponse>(
    "log-preview",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ log_text: logText }),
    },
    { preview: "" },
    CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
  );

  return data.preview;
};

export interface BackendHealth {
  connected: boolean;
  localModelAvailable?: boolean;
}

/** Checks the API connection and the local model's readiness. */
export const checkBackendHealth = async (): Promise<BackendHealth> => {
  try {
    const response = await fetch(`${API_BASE_URL}/health`, {
      method: "GET",
      signal: AbortSignal.timeout(CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION),
    });

    if (!response.ok) {
      return { connected: false };
    }
    const health = await response.json().catch(() => null);
    return {
      connected: true,
      ...(typeof health?.llm_available === "boolean" && {
        localModelAvailable: health.llm_available,
      }),
    };
  } catch (error: unknown) {
    console.error("Failed to check chatbot backend health:", error);
    return { connected: false };
  }
};

/**
 * Safe provider metadata returned by the backend.
 */
export interface ProviderMetadata {
  id: string;
  label: string;
  model: string;
  configured: boolean;
}

interface ProvidersResponse {
  providers: ProviderMetadata[];
}

/**
 * Send a request to the backend to create a new chat session and returns the id of the
 * chat session created.
 *
 * @returns A Promise resolving to the id of the new chat session
 */
export const createChatSession = async (): Promise<string> => {
  const data = await callChatbotApi<{ session_id: string }>(
    "sessions",
    { method: "POST" },
    { session_id: "" },
    CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
  );

  if (!data.session_id) {
    console.error(
      "Failed to create chat session: session_id missing in response",
      data,
    );
    return "";
  }

  return data.session_id;
};
function messageFromReply(reply: unknown): Message {
  return createBotMessage(
    typeof reply === "string" && reply.trim()
      ? reply
      : getChatbotText("errorMessage"),
  );
}

/**
 * Sends the user's message to the backend chatbot API and returns the bot's response.
 * If the API call fails or returns an invalid response, a fallback error message is used.
 *
 * @param sessionId - The session id of the chat
 * @param userMessage - The message input from the user
 * @returns A Promise resolving to a bot-generated Message
 */
export const fetchChatbotReply = async (
  sessionId: string,
  userMessage: string,
  signal?: AbortSignal,
  providerId = "local",
): Promise<Message> => {
  const requestBody = {
    message: userMessage,
    ...(providerId !== "local" ? { provider: providerId } : {}),
  };
  const data = await callChatbotApi<{ reply?: string }>(
    `sessions/${sessionId}/message`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody),
      signal,
    },
    {},
    CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE,
  );

  return messageFromReply(data?.reply);
};

/**
 * Fetches the messages the backend stored for a session.
 *
 * @param sessionId - The session id of the chat
 * @param signal - Signal used to cancel the request
 * @returns The history, or the reason why it could not be loaded
 */
export const fetchSessionHistory = async (
  sessionId: string,
  signal: AbortSignal,
): Promise<SessionHistory | HistoryError> => {
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/chatbot/sessions/${sessionId}/message`,
      {
        method: "GET",
        signal: AbortSignal.any([
          signal,
          AbortSignal.timeout(CHATBOT_API_TIMEOUTS_MS.FETCH_HISTORY),
        ]),
      },
    );

    if (response.status === 404) {
      return HISTORY_ERROR.NOT_FOUND;
    }
    return response.ok ? await response.json() : HISTORY_ERROR.UNAVAILABLE;
  } catch (error: unknown) {
    if (!signal.aborted) {
      console.error("Failed to fetch the chat history:", error);
    }
    return HISTORY_ERROR.UNAVAILABLE;
  }
};

/**
 * Sends the user's message with file attachments to the backend chatbot API.
 * Uses multipart/form-data to upload files along with the message.
 *
 * @param sessionId - The session id of the chat
 * @param userMessage - The message input from the user
 * @param files - Array of File objects to upload
 * @param signal - External abort signal for user-initiated cancellation
 * @returns A Promise resolving to a bot-generated Message
 */
export const fetchChatbotReplyWithFiles = async (
  sessionId: string,
  userMessage: string,
  files: File[],
  signal: AbortSignal,
  providerId = "local",
): Promise<Message> => {
  // Combine external signal with timeout using AbortSignal.any()
  const timeoutSignal = AbortSignal.timeout(
    CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE,
  );
  const combinedSignal = AbortSignal.any([signal, timeoutSignal]);

  try {
    const formData = new FormData();
    formData.append("message", userMessage);
    if (providerId !== "local") {
      formData.append("provider", providerId);
    }

    files.forEach((file) => {
      formData.append("files", file);
    });

    const response = await fetch(
      `${API_BASE_URL}/api/chatbot/sessions/${sessionId}/message/upload`,
      {
        method: "POST",
        body: formData,
        signal: combinedSignal,
      },
    );

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const errorMessage = errorData.detail || `HTTP error: ${response.status}`;
      console.error(`API error: ${response.status} - ${errorMessage}`);
      return createBotMessage(getChatbotText("errorMessage"));
    }

    const data = await response.json();
    return messageFromReply(data?.reply);
  } catch (error: unknown) {
    if (error instanceof DOMException && error.name === "AbortError") {
      if (signal.aborted) {
        console.error("API request cancelled by user");
      } else {
        console.error(
          `API request timed out after ${CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE}ms`,
        );
      }
    } else {
      console.error("API error uploading files:", error);
    }
    return createBotMessage(getChatbotText("errorMessage"));
  }
};

/**
 * Fetches the list of supported file extensions from the backend.
 *
 * @returns A Promise resolving to the supported extensions or null if failed
 */
export const fetchSupportedExtensions =
  async (): Promise<SupportedExtensions | null> => {
    try {
      const data = await callChatbotApi<SupportedExtensions>(
        "files/supported-extensions",
        { method: "GET" },
        { text: [], image: [], max_text_size_mb: 5, max_image_size_mb: 10 },
        CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
      );
      return data;
    } catch (error) {
      console.error("Failed to fetch supported extensions:", error);
      return null;
    }
  };

/**
 * Fetches the provider catalog exposed by the backend.
 *
 * @returns A Promise resolving to provider metadata, or an empty list if the
 * request fails
 */
export const fetchProviders = async (): Promise<ProviderMetadata[]> => {
  const data = await callChatbotApi<ProvidersResponse>(
    "providers",
    { method: "GET" },
    { providers: [] },
    CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
  );

  return data.providers;
};

/**
 * Sends a request to the backend to delete the chat session with session id sessionId.
 *
 * @param sessionId - The session id of the chat to delete
 */
export const deleteChatSession = async (sessionId: string): Promise<void> => {
  await callChatbotApi<void>(
    `sessions/${sessionId}`,
    { method: "DELETE" },
    undefined,
    CHATBOT_API_TIMEOUTS_MS.DELETE_SESSION,
  );
};

/**
 * Asks the backend to stop generating the reply of a chat session.
 * Aborting the request is not enough, because the backend finishes the reply
 * so that it can be restored after a page load.
 *
 * @param sessionId - The session id of the chat
 */
export const cancelChatbotReply = async (sessionId: string): Promise<void> => {
  await callChatbotApi<void>(
    `sessions/${sessionId}/message/cancel`,
    { method: "POST" },
    undefined,
    CHATBOT_API_TIMEOUTS_MS.CANCEL_MESSAGE,
  );
};

/**
 * Utility function to create a Message object from the bot,
 * using a UUID as the message ID.
 *
 * @param text - The text content of the bot's message
 * @returns A new Message object from the bot
 */
export const createBotMessage = (text: string): Message => ({
  id: uuidv4(),
  sender: "jenkins-bot",
  text,
});

/**
 * Converts a File object to a FileAttachment for display purposes.
 *
 * @param file - The File object to convert
 * @returns A FileAttachment object
 */
export const fileToAttachment = (file: File): FileAttachment => {
  const isImage = file.type.startsWith("image/");
  return {
    filename: file.name,
    type: isImage ? "image" : "text",
    size: file.size,
    mimeType: file.type || "application/octet-stream",
    previewUrl: isImage ? URL.createObjectURL(file) : undefined,
  };
};

/**
 * Validates if a file is supported for upload.
 *
 * @param file - The file to validate
 * @param supportedExtensions - The supported extensions config
 * @returns An object with isValid boolean and optional error message
 */
export const validateFile = (
  file: File,
  supportedExtensions?: SupportedExtensions | null,
): { isValid: boolean; error?: string } => {
  if (!supportedExtensions) {
    // Default validation if extensions not loaded
    const maxSize = 10 * 1024 * 1024; // 10 MB
    if (file.size > maxSize) {
      return { isValid: false, error: `File exceeds maximum size of 10 MB` };
    }
    return { isValid: true };
  }

  const extension = "." + file.name.split(".").pop()?.toLowerCase();
  const isTextFile = supportedExtensions.text.indexOf(extension) !== -1;
  const isImageFile = supportedExtensions.image.indexOf(extension) !== -1;

  if (!isTextFile && !isImageFile) {
    return {
      isValid: false,
      error: `Unsupported file type: ${extension}`,
    };
  }

  const maxSizeMb = isImageFile
    ? supportedExtensions.max_image_size_mb
    : supportedExtensions.max_text_size_mb;
  const maxSizeBytes = maxSizeMb * 1024 * 1024;

  if (file.size > maxSizeBytes) {
    return {
      isValid: false,
      error: `File exceeds maximum size of ${maxSizeMb} MB`,
    };
  }

  return { isValid: true };
};
