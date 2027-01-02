# User Interface

The chatbot UI is built using the following technologies:

- **Framework**: _React_
- **Language**: _TypeScript_
- **Build Tool**: _Vite_

The welcome screen uses [Jenkins artwork](https://www.jenkins.io/artwork/) from the
[User Guide AI Chatbot plugin](https://github.com/jenkinsci/user-guide-ai-chatbot-plugin)
under the [CC BY-SA 3.0 license](https://creativecommons.org/licenses/by-sa/3.0/).
The launcher and drawer controls use [Material Design icons](https://github.com/google/material-design-icons)
under the [Apache 2.0 license](https://www.apache.org/licenses/LICENSE-2.0).

## Directory Structure (`/frontend`)

- `frontend/`
  - `src/`
    - `api/`: API utilities for backend communication
    - `components/`: React components
    - `data/`: Static text used in the UI
    - `model/`: TypeScript interfaces and types
    - `styles/`: Style definitions
    - `tests/`: Unit and Integration Tests for the frontend
    - `utils/`: Utility functions
  - `vite.config.ts`: Vite configuration file
  - `package.json`: NPM metadata and scripts

## Setup and Use

Start the [backend](../setup/README.md) from the repository root in one terminal.
In another terminal at the same location, run the plugin.

```bash
mvn hpi:run
```

Maven installs the Node.js version pinned in [pom.xml](../../pom.xml), installs
dependencies and builds the frontend into `src/main/webapp/static/`.

For standalone development with Node.js and npm, start at the repository root.

```bash
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`. If that port is busy, Vite may select another one.
The frontend sends API requests to `http://localhost:8000` by default.
Set `VITE_API_BASE_URL` before starting Vite to use another backend. In Jenkins,
the URL configured by the plugin takes precedence. See [frontend checks](../README.md#check-the-frontend).

## Using the Chatbot in Jenkins

Open the launcher in the bottom-right corner and select **New chat**.
Choose a provider next to the send button. Press **Enter** to send or **Shift+Enter** for a new line.
Use the attachment control to add [supported files](../chatbot-core/api/api.md#post-apichatbotsessionssession_idmessageupload).

Use the export menu in the header to download the current chat as plain text,
Markdown, Word or PDF. In a Jenkinsfile code block, **Check** runs the structural
validator, **Copy** copies the code and **Download** saves just the Jenkinsfile.

### Chat history

When you refresh the page, the chatbot restores the tab's conversations and
the last active chat from `sessionStorage`.

Chats can reappear after you close the tab or browser. The chatbot saves only
the IDs and creation times of up to 20 recent chats in `localStorage`.
When you open the chatbot in a tab with no chats, it uses those IDs to fetch
messages from the backend and lists the chats newest first.

If the backend is unavailable, the browser keeps the IDs for a later attempt.
If the backend reports that a chat no longer exists, the browser forgets its ID.

To delete the current conversation, select **Clear chat** in the header.
You can also select the trash icon next to a conversation in **Chat history**.
Choose **Delete** to confirm or **Cancel** to keep the chat.

## UI Integration in Jenkins

To inject the React-based chatbot into the Jenkins interface, the plugin uses a `PageDecorator` extension along with a Jelly template. In this way the chatbot is injected globally across all pages in Jenkins.

### `ChatbotGlobalDecorator.java`

This Java file is placed in:

```
src/main/java/io/jenkins/plugins/chatbot/ChatbotGlobalDecorator.java
```

The `ChatbotGlobalDecorator` is a Jenkins extension that allows injecting custom HTML or scripts into the global page layout.

This registers a decorator that looks for a corresponding Jelly template to render additional content on all pages.

### Jelly: `footer.jelly`

The Jelly file is placed in:

```
src/main/resources/io/jenkins/plugins/chatbot/ChatbotGlobalDecorator/footer.jelly
```

Its purpose is to inject the React root element and the compiled JavaScript bundle (built with Vite) into the page:

- `<div id="chatbot-root"></div>` serves as the mount point for the React application.
- The script loads the compiled JavaScript file from the plugin's static resources:
  ```
  src/main/webapp/static/assets/index.js
  ```
