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
> **Note**:  
> It is encouraged to use the latest **Node.js LTS** (the Maven build uses Node.js 22.14.0, pinned in `pom.xml`).  
> Ensure `npm` is available in your environment.

To build and run the frontend as part of the Jenkins plugin:

1. Navigate to the frontend directory:
    ```bash
    cd frontend
    ```

2. Install dependencies:
    ```bash
    npm install
    ```

3. Build the frontend and copy the output to Jenkins:
    ```bash
    npm run build
    ```

    This command builds the frontend using Vite and writes the compiled assets directly to this folder, which is ignored in Git:

    ```
    src/main/webapp/static/
    ```

4. Move back to the project root and start Jenkins:
    ```bash
    cd ..
    mvn hpi:run
    ```

## Using the Chatbot in Jenkins

Once Jenkins is running:

- Look for a 💬 button in the **bottom-right corner**.
- Click it to toggle the chatbot panel.
- You can:
  - Type or paste questions (supports multiline)
  - Press `Enter` to send
  - Press `Shift + Enter` for a new line
  - Open **Chat history** in the header to switch conversations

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
If the backend cannot delete the chat, the chat stays and you can try again.

## UI Integration in Jenkins

To inject the React-based chatbot into the Jenkins interface, the plugin uses a `PageDecorator` extension along with a Jelly template. In this way the chatbot is injected globally across all pages in Jenkins.

### `ChatbotGlobalDecorator.java`

This java file is placed in:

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
