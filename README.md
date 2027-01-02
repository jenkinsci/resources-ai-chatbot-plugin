# Resources AI Chatbot Plugin

## Introduction

Beginners often struggle to take their first steps with Jenkins’ documentation and available resources. To address this challenge, this plugin integrates an AI-powered assistant directly into the Jenkins interface. It offers quick, intuitive support to users of all experience levels through a simple conversational UI.

The plugin is designed to reduce the learning curve for newcomers while also improving accessibility and productivity for experienced users.

This plugin was developed as part of a Google Summer of Code 2025 and 2026 project. 

## Prerequisites

- **Python**: 3.12 or 3.13
- **Build tools**: `make`, `cmake` (≥3.14), C/C++ compiler (`gcc`/`clang`/MSVC)
- **Java**: JDK 17+ and Maven 3.9.6+ (for plugin development)

### Example system package installation

```bash
# Ubuntu 26.04 (including WSL): Python 3.12 comes from the deadsnakes PPA
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt install -y make cmake gcc g++ python3.12 python3.12-venv python3.12-dev

# macOS
brew install cmake python@3.12 && xcode-select --install

```

On Ubuntu 26.04, `python3` is Python 3.14, which the pinned dependencies do not support. Run `make setup-backend PYTHON=python3.12` once before the other `make` commands.

## Getting Started

The plugin can be installed from **Manage Jenkins > Plugins**. The plugin provides the chatbot interface, while the FastAPI service runs separately.
For a local installation, clone this repository, start the backend with `make api`, and configure the backend URL under **Manage Jenkins > System**.
See the [plugin installation guide](docs/plugin-installation.md) for the complete setup and deployment instructions.

There are two ways to run the API locally, depending on your use case:

### Option 1: Lite Mode (Recommended for Most Contributors)

Use this if you're working on the API, backend logic, data pipeline, or tests and don't need to test the actual chatbot responses.

```bash
make dev-lite
```

This will:

- Set up the Python environment automatically
- Install dependencies on first setup without downloading the 4 GB chat model
- Start the API server without loading the LLM

The API will be available at `http://127.0.0.1:8000` within a few minutes.

Verify it's working:

```bash
curl -X POST http://127.0.0.1:8000/api/chatbot/sessions
```

Lite mode skips local inference. You can create sessions and validate Jenkinsfiles. For replies, configure a [hosted provider](docs/chatbot-core/litellm.md). Context search requires the relevant indexes.

### Option 2: Full Mode (For Testing Chat Functionality)

Use this if you need to test the chatbot with real LLM responses or work on model-specific features.

First, complete the full setup in the [setup guides](docs/setup/README.md). This includes installing llama-cpp-python and downloading the 4 GB model.

Then run:

```bash
make api
```

The API will be available at `http://127.0.0.1:8000`.

**What works:** Local chat completions with the model installed

See [docs/README.md](docs/README.md) for detailed explanations.

---

## 🎥 Setup Video Tutorial

### How to Set It Up Locally (from GitHub)

[![How to Set It Up Locally (from GitHub)](https://img.youtube.com/vi/Dc-TSGFXtig/0.jpg)](https://youtu.be/Dc-TSGFXtig)

### How to Install It in Jenkins (through Manage Jenkins)

[![How to Install It in Jenkins (through Manage Jenkins)](https://img.youtube.com/vi/0Rcm1oXtaiY/0.jpg)](https://youtu.be/0Rcm1oXtaiY)

## Troubleshooting

### Model Downloads

- **Symptom**: The application appears "stuck" or frozen during the first run of the data pipeline or API.
- **Cause**: The system is downloading the embedding model (`all-MiniLM-L6-v2`, ~80 MB) or initializing the LLM.
- **Solution**: This is normal behavior for the first run. Please wait for a few minutes. Ensure you have a stable internet connection.
- **Installed plugin cannot connect**: Confirm that the FastAPI service is
  running with `make api`, then check the backend URL under **Manage Jenkins >
  System**. The configured URL must be reachable from Jenkins and your browser.

### Python Version Mismatches

- **Symptom**: `SyntaxError` or `ModuleNotFoundError` during setup or execution.
- **Solution**:
  - Ensure you are using **Python 3.12 or 3.13**. Verify with `python --version`.
  - Ensure the virtual environment is activated:
    ```bash
    source chatbot-core/venv/bin/activate
    ```

### Common Startup Errors

- **Memory Limits**: If the process is killed (e.g., `OOM Killed`), ensure your machine has sufficient RAM (at least 8 GB recommended for full mode). Try running in **Lite Mode** (`make dev-lite`) first.
- **Missing Dependencies**: If you see import errors, re-run dependency installation:
  ```bash
  pip install -r chatbot-core/requirements.txt
  ```
- **llama-cpp-python installation fails**: Ensure build tools (gcc, cmake) are installed. See the [setup guides](docs/setup/README.md) for platform-specific instructions.

### Verification Steps

To confirm your local setup is correct:

1. From the repository root, run `make dev-lite`. Make activates the environment for its own commands.
2. In another terminal, run `curl -i -X POST http://127.0.0.1:8000/api/chatbot/sessions`.
3. Check for HTTP 201 and a JSON response containing `session_id`.

For more details, see the [setup guides](docs/setup/README.md).

## Developer Documentation

See the [testing guide](docs/README.md#tests) for backend, frontend and plugin checks.

Development-related documentation can be found in the [`docs/`](docs/) directory.

- [Setup Guides](docs/setup/README.md)
- [Windows/WSL2 Setup Guide](docs/setup/windows.md) — for contributors on Windows machines
- [macOS/Apple Silicon Setup Guide](docs/setup/macos.md) — for contributors on Mac M1/M2/M3

## Contributing

Refer to our [contribution guidelines](https://github.com/jenkinsci/.github/blob/master/CONTRIBUTING.md)

## LICENSE

Licensed under MIT, see [LICENSE](LICENSE.md)
