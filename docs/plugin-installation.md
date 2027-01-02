# Chatbot Plugin Installation and Setup

## Overview

The Resources AI Chatbot frontend is bundled inside the Jenkins plugin. After
installing the plugin, Jenkins serves the chatbot UI without a separate
frontend server.

The chatbot backend runs as a separate FastAPI service. The plugin connects to
it using the backend URL configured in Jenkins.

```text
Jenkins plugin (bundled frontend) ──> FastAPI backend
```

## Install the Released Plugin

1. Open **Manage Jenkins > Plugins**.
2. Search for **Resources AI Chatbot** in the available plugins.
3. Install the plugin and restart Jenkins if requested.
4. Open the chatbot from the button in the bottom-right corner.

The released plugin already contains the chatbot frontend. Users do not need
to build or start a separate frontend application.

## Prepare RAG Data

First [prepare the data pipeline inputs](README.md#data-pipeline), including the Update Center snapshot.
Then generate the retrieval data and vector indexes from the repository root.

```bash
make run-data-pipeline
```

This collects, processes, chunks, embeds, and stores the configured data
sources. The backend can start without this step, but RAG-based answers will
not work until the required indexes have been created.

## Start the Backend

From the repository root, run:

```bash
make api
```

The default backend URL is:

```text
http://localhost:8000
```

### Start the Backend Automatically

If the backend runs on the same machine as Jenkins, run `make setup-backend`
once, then select **Run on this Jenkins machine** under **Manage Jenkins >
System** and enter the full path to the `chatbot-core` folder.

Jenkins then starts the backend on startup and stops it on shutdown. If a
backend is already running at the configured URL, it is used instead. Output
goes to `$JENKINS_HOME/logs/resources-ai-chatbot-backend.log`, and startup
problems are shown in **Manage Jenkins**. This requires a local backend URL
with a port, such as `http://localhost:8000`.

## Use an External Backend

To connect the plugin to a backend that you start yourself, on this machine or
another one:

1. Go to **Manage Jenkins > System**.
2. Find **Resources AI Chatbot Plugin**.
3. Select **Use an external backend** and enter the FastAPI backend URL.
4. Click **Test connection**.
5. Save the configuration.

The URL must use `http://` or `https://`. For example:

```text
http://localhost:8000
https://chatbot.example.com
```

**Test connection** checks the URL from Jenkins. The chatbot runs in the
browser and connects to the same URL, so your users must be able to reach it
too. "The local model is not loaded" is not an error: hosted providers work
without a local model.

The plugin stores only this URL and the auto-start settings. API keys are not
entered or returned through this Jenkins configuration.

## Local Plugin Development

Run the backend and Jenkins in separate terminals.

**Terminal 1 — FastAPI backend**

```bash
make api
```

**Terminal 2 — Jenkins plugin**

```bash
mvn hpi:run
```

The Maven build compiles the frontend and packages it into the plugin before
Jenkins starts. A separate frontend server is not required for this flow.

If frontend assets need to be built independently, run this from the
repository root before starting Jenkins:

```bash
make build-frontend
```

This is normally unnecessary because `mvn hpi:run` builds the frontend as part
of the plugin lifecycle.

For frontend-only development, the frontend can also be started separately:

```bash
cd frontend
npm ci
npm run dev
```

## Backend Status

Hover over or focus the status in the header to see the latest health check and its time.

- **Connecting…** appears while the first check is pending.
- **Connected** means the backend is reachable.
- **Local model unavailable** means the backend is reachable but local replies are unavailable. You can still check Jenkinsfiles or select a configured hosted provider.
- **Offline** means the backend could not be reached.

## Troubleshooting

If the chatbot cannot connect:

1. Confirm that the FastAPI service is running.
2. Click **Test connection** under **Manage Jenkins > System > Resources AI Chatbot Plugin**.
3. Confirm that the configured URL is also reachable from your browser.
4. Refresh the Jenkins page after changing the configuration.

If RAG answers are unavailable, confirm that `make run-data-pipeline` finished successfully and check `logs/data-pipeline.log` for errors.

If the frontend appears stale during local development, run `make build-frontend` and restart Jenkins.
