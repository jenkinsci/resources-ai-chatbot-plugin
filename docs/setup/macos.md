# macOS / Apple Silicon Setup Guide

This guide provides step-by-step instructions for setting up the Jenkins AI Chatbot plugin locally on macOS with Apple Silicon (M1/M2/M3).

## Prerequisites

- macOS with Apple Silicon (M1, M2, or M3)
- Python 3.12 or 3.13
- Node.js for standalone frontend development (Maven installs its own version)
- Java JDK 17+ and Maven 3.9.6+
- Homebrew

## Installation Steps

### 1. Install System Dependencies

```bash
brew install cmake
xcode-select --install
```

If neither supported Python version is installed, run `brew install python@3.13`.

### 2. Clone the Repository

```bash
git clone https://github.com/jenkinsci/resources-ai-chatbot-plugin
cd resources-ai-chatbot-plugin
```

### 3. Set Up the Backend

From the repository root, run `cd chatbot-core`. Create the virtual environment with the command for your installed Python version.

- Python 3.12 — `python3.12 -m venv venv`
- Python 3.13 — `python3.13 -m venv venv`

Activate the environment and install dependencies.

```bash
source venv/bin/activate
pip install -r requirements-cpu.txt
```

For local replies, run `pip install llama-cpp-python` in this environment and continue with steps 4 and 5.
For a [hosted provider](../chatbot-core/litellm.md), skip to step 6.

### 4. Download the LLM Model (~4 GB)

```bash
mkdir -p api/models/mistral
curl -L -o api/models/mistral/mistral-7b-instruct-v0.2.Q4_K_M.gguf \
  https://huggingface.co/TheBloke/Mistral-7B-Instruct-v0.2-GGUF/resolve/main/mistral-7b-instruct-v0.2.Q4_K_M.gguf
```

### 5. Enable Apple Metal GPU Acceleration

Open `chatbot-core/api/config/config.yml` and change:

```diff
- gpu_layers: 0
+ gpu_layers: 32
```

A Metal-enabled build can offload layers to the GPU. Adjust the layer count to fit available memory.

### 6. Run the Data Pipeline

Return to the repository root with `cd ..` and [prepare the pipeline inputs](../README.md#data-pipeline).

```bash
make run-data-pipeline
```

Monitor progress:

```bash
tail -f logs/data-pipeline.log
```

> **Note:** This may take a while. This only needs to be run once. Embeddings are persisted to disk.

### 7. Start the Backend

From the repo root:

```bash
make api
```

API available at `http://127.0.0.1:8000`

### 8. Run the Frontend or Jenkins Plugin

For frontend-only development, run the Vite development server in a new terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`.

To test the bundled frontend in Jenkins, keep the backend running and start the plugin from the repository root in a second terminal:

```bash
mvn hpi:run
```

## Verifying Your Setup

Open the URL printed by Vite or the Jenkins URL shown by Maven and send a test message from the chatbot panel.

You can also verify the API directly:

```bash
curl -X POST http://127.0.0.1:8000/api/chatbot/sessions \
  -H "Content-Type: application/json"
```

## Common Issues

### LLM not loading

- Ensure `llama-cpp-python` is installed in the venv
- Verify the model file exists at `chatbot-core/api/models/mistral/mistral-7b-instruct-v0.2.Q4_K_M.gguf`

### Slow responses

- Check Metal support with `system_profiler SPDisplaysDataType | grep Metal`.
- Check the startup logs for GPU offloading.

### Backend already set up

Make reuses the environment created in step 3. If installation failed, follow
the [environment recovery instructions](README.md#what-does-setup-backend-do).
