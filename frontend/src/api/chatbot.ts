import { type Message, type FileAttachment } from "../model/Message";
import { getChatbotText } from "../data/chatbotTexts";
import { v4 as uuidv4 } from "uuid";
import {
  CHATBOT_API_TIMEOUTS_MS,
  API_BASE_URL,
  WS_BASE_URL,
  JENKINS_CRUMB_FIELD,
  JENKINS_CRUMB_VALUE,
} from "../config";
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

/**
 * Checks whether the chatbot backend is reachable.
 *
 * @returns A Promise resolving to true when the backend health endpoint responds successfully
 */
export const checkBackendHealth = async (): Promise<boolean> => {
  try {
    const response = await fetch(`${API_BASE_URL}/health`, {
      method: "GET",
      signal: AbortSignal.timeout(CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION),
    });

    return response.ok;
  } catch (error: unknown) {
    console.error("Failed to check chatbot backend health:", error);
    return false;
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

  const botReply = data.reply || getChatbotText("errorMessage");
  return createBotMessage(botReply);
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

    // Prepare headers with CSRF token
    const headers: Record<string, string> = {};
    if (JENKINS_CRUMB_FIELD && JENKINS_CRUMB_VALUE) {
      headers[JENKINS_CRUMB_FIELD] = JENKINS_CRUMB_VALUE;
    }

    const response = await fetch(
      `${API_BASE_URL}/api/chatbot/sessions/${sessionId}/message/upload`,
      {
        method: "POST",
        headers,
        body: formData,
        credentials: "same-origin", // Send cookies for authentication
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
    const botReply = data.reply || getChatbotText("errorMessage");
    return createBotMessage(botReply);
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
 * Short-lived single-use WebSocket stream ticket response.
 */
export interface StreamTicketResponse {
  ticket: string;
  expires_in: number;
}

/**
 * Requests a short-lived, single-use WebSocket stream ticket through the
 * Java Gatekeeper proxy (which injects the verified Jenkins user_id or
 * strips it for anonymous callers).
 *
 * @param sessionId - The session id of the chat
 * @returns A Promise resolving to the one-time ticket string, or null on failure
 */
export const requestStreamTicket = async (
  sessionId: string,
  signal?: AbortSignal,
): Promise<string | null> => {
  const data = await callChatbotApi<StreamTicketResponse | null>(
    `sessions/${encodeURIComponent(sessionId)}/stream-ticket`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
      signal,
    },
    null,
    CHATBOT_API_TIMEOUTS_MS.CREATE_SESSION,
  );

  return data?.ticket || null;
};

/**
 * Streams a chatbot reply token-by-token over WebSocket using a single-use
 * stream ticket obtained via the Java Gatekeeper proxy (Issue #167 / Epic #78).
 * Never passes user_id on the WebSocket URL.
 *
 * @param sessionId - The session id of the chat
 * @param userMessage - The message input from the user
 * @param onToken - Callback invoked for each streamed token
 * @param signal - Optional AbortSignal for cancellation
 * @returns A Promise resolving to the completed bot Message
 */
export const streamChatbotReply = async (
  sessionId: string,
  userMessage: string,
  onToken: (token: string) => void,
  signal?: AbortSignal,
): Promise<Message> => {
  if (signal?.aborted) {
    return createBotMessage(getChatbotText("errorMessage"));
  }

  const ticket = await requestStreamTicket(sessionId, signal);
  if (!ticket) {
    console.error("Failed to obtain WebSocket stream ticket");
    return createBotMessage(getChatbotText("errorMessage"));
  }

  const wsUrl = `${WS_BASE_URL}/api/chatbot/sessions/${encodeURIComponent(
    sessionId,
  )}/stream?ticket=${encodeURIComponent(ticket)}`;

  return new Promise<Message>((resolve) => {
    let accumulated = "";
    let settled = false;

    const ws = new WebSocket(wsUrl);

    const finish = (text: string) => {
      if (settled) {
        return;
      }
      settled = true;
      signal?.removeEventListener("abort", handleAbort);
      if (
        ws.readyState === WebSocket.OPEN ||
        ws.readyState === WebSocket.CONNECTING
      ) {
        ws.close();
      }
      resolve(createBotMessage(text));
    };

    const handleAbort = () => {
      console.error("WebSocket stream cancelled by user");
      finish(accumulated || getChatbotText("errorMessage"));
    };

    signal?.addEventListener("abort", handleAbort, { once: true });

    ws.onopen = () => {
      ws.send(JSON.stringify({ message: userMessage }));
    };

    ws.onmessage = (event: MessageEvent) => {
      try {
        const payload = JSON.parse(String(event.data));
        if (typeof payload.token === "string") {
          accumulated += payload.token;
          onToken(payload.token);
        } else if (payload.end) {
          finish(accumulated || getChatbotText("errorMessage"));
        } else if (payload.error) {
          console.error("WebSocket stream error:", payload.error);
          finish(accumulated || getChatbotText("errorMessage"));
        }
      } catch (err) {
        console.error("Failed to parse WebSocket message:", err);
      }
    };

    ws.onerror = (err) => {
      console.error("WebSocket connection error:", err);
      finish(accumulated || getChatbotText("errorMessage"));
    };

    ws.onclose = () => {
      finish(accumulated || getChatbotText("errorMessage"));
    };
  });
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
