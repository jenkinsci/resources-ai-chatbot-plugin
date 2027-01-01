# API

This section documents the API component of the chatbot. It exposes the functionality as a RESTful service using FastAPI.

## Starting the server

Start the FastAPI service from the repository root with the Makefile targets. The targets create the Python environment and install dependencies when they are not already available.

For API, backend, or data-pipeline development, use lite mode:

```bash
make dev-lite
```

Lite mode starts the service without loading a local LLM. Use full mode when you need local model responses:

```bash
make api
```

Full mode requires the GGUF model described in the [setup guide](../../setup/README.md).
The API is available at `http://127.0.0.1:8000` by default.

If you do not want to download the local model, configure a hosted provider and its API key for LiteLLM, then start the backend in lite mode. The selected provider is used for chat requests through the same API, so local model inference is not required for hosted-provider usage. Provider configuration is documented in the [third-party provider integration guide](../litellm.md).

For local plugin development, keep the backend running in one terminal and start Jenkins with the bundled frontend in another:

```text
Terminal 1: make api
Terminal 2: mvn hpi:run
```

The plugin installation and backend URL configuration are documented in the [plugin installation guide](../../plugin-installation.md).

## Available Endpoints

Here’s a summary of the API routes and their expected request/response structures:

The following table summarizes all API routes:

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/chatbot/sessions` | POST | Create a new chat session |
| `/api/chatbot/sessions/{session_id}/message` | POST | Send a message to the chatbot |
| `/api/chatbot/sessions/{session_id}/message` | GET | Retrieve conversation history |
| `/api/chatbot/sessions/{session_id}/message/upload` | POST | Send a message with file attachments |
| `/api/chatbot/sessions/{session_id}/message/cancel` | POST | Cancel the reply being generated |
| `/api/chatbot/sessions/{session_id}` | DELETE | Delete a session |
| `/api/chatbot/sessions/{session_id}/stream` | WebSocket | Real-time token streaming |
| `/api/chatbot/files/supported-extensions` | GET | List supported upload file types |
| `/api/chatbot/log-preview` | POST | Prepare a sanitized build-log excerpt (see the [diagnosis guide](../diagnosis-agent.md)) |
| `/api/chatbot/providers` | GET | List the available LLM providers (see the [provider guide](../litellm.md)) |
| `/health` | GET | Service health check |

### `POST /api/chatbot/sessions`

Creates a new chat session.

**Response:**
```json
{
  "session_id": "string"
}
```

### `POST /api/chatbot/sessions/{session_id}/message`

Sends a user message to the chatbot and receives a generated response.

**Request body:**
```json
{
  "message": "string"
}
```

**Response:**
```json
{
  "reply": "string"
}
```

---

### `DELETE /api/chatbot/sessions/{session_id}`

Deletes an existing session. A reply that is still being generated for it is cancelled.

**Response:**
```json
{
  "message": "Session {session_id} deleted."
}
```

---

### `GET /api/chatbot/sessions/{session_id}/message`

Retrieves the conversation history for a session. Restores persisted sessions from disk if they are not currently in memory.

**Response:**
```json
{
  "session_id": "string",
  "messages": [
    {
      "role": "human",
      "content": "string"
    },
    {
      "role": "ai",
      "content": "string"
    }
  ],
  "generating": false
}
```

`generating` is `true` while a reply is still being generated. The reply is added to `messages` once it is completed.

**Error responses:**
- `404 Not Found`: Session does not exist.

---

### `POST /api/chatbot/sessions/{session_id}/message/upload`

Sends a user message with optional file attachments to the chatbot. Files are processed and their content is included in the context for the LLM.

**Request:**
- Content-Type: `multipart/form-data`
- `message` (form field, required): The user message.
- `files` (file field, optional): One or more uploaded files.

Supported file types include text files (`.txt`, `.log`, `.md`, `.json`, `.xml`, `.yaml`, `.yml`, code files) and image files (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.bmp`). Use the `/files/supported-extensions` endpoint for the full list.

At most 10,000 characters of a text file are used. A longer log (`.log`, or `.txt` with a Jenkins failure in it) is reduced to its errors, the lines around them if all of them fit, and as much of its end as fits. Any other longer file keeps its start.

**Response:**
```json
{
  "reply": "string"
}
```

**Error responses:**
- `404 Not Found`: Session does not exist.
- `400 Bad Request`: Unsupported file type, file too large, or content type mismatch.
- `422 Unprocessable Entity`: Both message is empty and no files provided.

---

### `POST /api/chatbot/sessions/{session_id}/message/cancel`

Cancels the reply that is being generated for a session. The message and the reply are not added to the conversation history.

Closing the request of a message does not cancel its reply. The backend finishes it, so that the page can restore it after a reload.

The local model stops at the next token. A request that was already sent to a hosted provider can't be stopped, but its reply is dropped.

**Response:**
```json
{
  "cancelled": true
}
```

`cancelled` is `false` if no reply was being generated.

---

### `WebSocket /api/chatbot/sessions/{session_id}/stream`

WebSocket endpoint for real-time token streaming. Streams chatbot responses token-by-token for a more interactive user experience.

**Connection:** Upgrade to WebSocket at the endpoint URL.

**Send (JSON):**
```json
{
  "message": "string"
}
```

**Receive (JSON, streamed token-by-token):**
```json
{"token": "partial response text"}
```

When the response is complete:
```json
{"end": true}
```

**Error responses (JSON over WebSocket):**
- `{"error": "Session not found"}`: Invalid session ID (connection closed after sending).
- `{"error": "Invalid JSON format."}`: Malformed input message.
- `{"error": "An unexpected error occurred."}`: Unexpected server error during streaming.

---

### `GET /api/chatbot/files/supported-extensions`

Returns the list of supported file extensions for upload, along with size limits.

**Response:**
```json
{
  "text": [".bash", ".bat", ".c", ".cfg", ".cmd", ".conf", ".cpp", ".cs", ".css", ".csv", ".dockerfile", ".dockerignore", ".editorconfig", ".env", ".eslintrc", ".gitignore", ".go", ".gradle", ".groovy", ".h", ".hpp", ".html", ".ini", ".java", ".jenkinsfile", ".js", ".json", ".kt", ".less", ".log", ".md", ".pom", ".prettierrc", ".properties", ".ps1", ".py", ".rb", ".rs", ".scss", ".sh", ".sql", ".swift", ".toml", ".ts", ".tsx", ".txt", ".xml", ".yaml", ".yml", ".zsh"],
  "image": [".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"],
  "max_text_size_mb": 5.0,
  "max_image_size_mb": 10.0
}
```

> **Note:** The exact list of extensions and size limits are defined in `api/services/file_service.py` and may change as new file types are added.

---

### `GET /health`

Health check endpoint for container orchestration (Kubernetes, Docker, etc.).

> **Note:** This endpoint is registered on the root application, not under the `/api/chatbot` prefix.

**Response:**
```json
{
  "status": "healthy",
  "llm_available": true
}
```

The `llm_available` field indicates whether the local LLM model is loaded and ready to generate responses. It is `false` in lite mode, including when lite mode is being used with a hosted provider. Hosted-provider availability depends on the selected provider configuration and API key.

## Architecture Overview

The API is organized with a clean separation of concerns:

- **Controller layer** (`api/routes/`): Defines FastAPI routes. Responsible for request validation, status code handling, and delegating logic to services.
- **Service layer** (`api/services/`): Implements the core logic of chat handling, including memory management, retrieval, and LLM generation.
- **Model/schema definitions** (`api/models/`): Contains Pydantic classes for request/response models and the LLM abstraction interface.
- **Prompt builder** (`api/prompts/`): Contains utilities to structure LLM prompts in a consistent format.
- **Configuration** (`api/config/`): Handles loading configuration from `config.yml`.

## Session Memory Management

Chat memory is managed **in-memory** using the `ChatMemory` class (`api/services/memory.py`), stored in a module-level dictionary keyed by `session_id`.

This allows the assistant to maintain conversation history across multiple chats. Sessions are also persisted to disk as JSON files, enabling recovery across server restarts. A background task periodically cleans up expired sessions based on the configured timeout.

## LLM Abstraction and Extensibility

The API uses an abstract base class (`LLMProvider`) to decouple the chatbot logic from the underlying language model.

The provider abstraction supports both the local `llama_cpp_provider`, which runs a GGUF model, and hosted providers routed through LiteLLM.

Hosted-provider API keys are supplied through the local environment configuration and are not returned by the provider API. See the [third-party provider integration guide](../litellm.md) for provider setup and model selection.
