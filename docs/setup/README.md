# Setup Instructions

This guide provides installation instructions for Linux and Windows, along with automated setup using the Makefile.

For macOS/Apple Silicon contributors, see the [macOS/Apple Silicon Setup Guide](macos.md).

## Choose Your Setup Method

### Quick Start (Lite Mode)

**For:** Most contributors working on API, backend, or data pipeline features

```bash
make dev-lite
```

This will:

- Set up the Python virtual environment
- Install dependencies on first setup. Add `IS_CPU_REQ=1` for CPU-only packages.
- Start the API server without loading the LLM

The API runs at `http://127.0.0.1:8000` within a few minutes.

Lite mode skips local inference. You can create sessions and validate Jenkinsfiles. For replies, configure a [hosted provider](../chatbot-core/litellm.md). Context search requires the relevant indexes.

**Use this when:**

- Working on API endpoints or backend services
- Developing data pipeline features
- Running tests
- You don't need to test actual chatbot responses

### Full Installation (With LLM)

**For:** Testing complete chat functionality or working on model-specific features

Follow the platform-specific installation guide below to:

- Install `llama-cpp-python` for local inference
- Download the 4 GB Mistral model
- Set up the complete environment

On Linux or WSL, run `make api` from the repository root. On native Windows, use the PowerShell instructions below.

**Works:** Local chat completions with the model installed

**Use this when:**

- Testing the complete chatbot experience
- Working on prompt engineering or model integration
- Debugging inference issues
- Preparing for production deployment

---

## Installation Guide for Linux

### Prerequisites

- Python 3.12 or 3.13
- Git (to clone the repository)
- JDK 17 or later and Maven 3.9.6 or later for plugin development
- Sufficient disk space (at least 5 GB for models and dependencies)

### Installation Steps

1. **Clone the Repository**

   Clone this repository and open a terminal at its root.

2. **Build the Maven Project**
   ```bash
   mvn install
   ```
3. **Set Up the Python Environment**

   Navigate to the Python subproject directory:

   ```bash
   cd chatbot-core
   ```

   Create the virtual environment with the command for your installed Python version.

   - Python 3.12 — `python3.12 -m venv venv`
   - Python 3.13 — `python3.13 -m venv venv`

   Activate the virtual environment

   ```bash
   source venv/bin/activate
   ```

4. **Install the dependencies**

   ```bash
   pip install -r requirements.txt
   # Only for local inference
   pip install llama-cpp-python
   ```

   > **Note:** The backend requires `python-multipart` for multipart form handling.
   > This dependency is included in the requirements file, but if you encounter
   > runtime errors related to multipart requests, ensure it is installed:
   >
   > ```bash
   > pip install python-multipart
   > ```

5. **Set `PYTHONPATH` to the current directory (`chatbot-core/`)**
   ```bash
   export PYTHONPATH="$PWD"
   ```
6. **Download the model for local inference**
   1. Create the model directory if it doesn't exist:
      ```bash
      mkdir -p api/models/mistral
      ```
   2. Download the Mistral 7B Instruct model from Hugging Face:
      - Go to https://huggingface.co/TheBloke/Mistral-7B-Instruct-v0.2-GGUF
      - Download the file named `mistral-7b-instruct-v0.2.Q4_K_M.gguf`
      - Place the downloaded file in `api/models/mistral/`

From `chatbot-core/` with the environment active, run `python -m uvicorn api.main:app --reload`.
When `llama-cpp-python` is installed, the default configuration requires the model file at startup.
Without the package, the local provider is disabled.

## Installation Guide for Windows

This guide provides step-by-step instructions for installing and running the Jenkins Chatbot on Windows systems.

> **Note:** For a WSL2-based setup that uses the Makefile targets, see the [Windows/WSL2 Setup Guide](windows.md).

### Prerequisites

- Windows 10 or 11
- Python 3.12 or 3.13
- Git (to clone the repository)
- JDK 17 or later and Maven 3.9.6 or later for plugin development
- Sufficient disk space (at least 5 GB for models and dependencies)

### Installation Steps

1. **Clone the Repository**

   Clone this repository and open a terminal at its root.

2. **Build the Maven Project**
   ```powershell
   mvn install
   ```
3. **Set Up the Python Environment**

   Navigate to the Python subproject directory:

   ```powershell
   cd chatbot-core
   ```

   Create the virtual environment with the command for your installed Python version.

   - Python 3.12 — `py -3.12 -m venv venv`
   - Python 3.13 — `py -3.13 -m venv venv`

   Activate the virtual environment

   ```powershell
   .\venv\Scripts\Activate.ps1
   ```

4. **Install Dependencies**

   Install the Python dependencies using the CPU-only requirements file to avoid NVIDIA CUDA dependency issues:

   ```powershell
   pip install -r requirements-cpu.txt
   # Only for local inference
   pip install llama-cpp-python
   ```

   > **Note:** The backend requires `python-multipart` for multipart form handling.
   > This dependency is included in the requirements file, but if you encounter
   > runtime errors related to multipart requests, ensure it is installed:
   >
   > ```powershell
   > pip install python-multipart
   > ```

   > **Note**: If you encounter any dependency issues, especially with NVIDIA packages, use the `requirements-cpu.txt` file which excludes GPU-specific dependencies.

5. **Set the PYTHONPATH**

   Set the PYTHONPATH environment variable to the current directory:

   ```powershell
   $env:PYTHONPATH = (Get-Location).Path
   ```

6. **Download the model for local inference**
   1. Create the model directory if it doesn't exist:
      ```powershell
      New-Item -ItemType Directory -Force -Path api\models\mistral
      ```
   2. Download the Mistral 7B Instruct model from Hugging Face:
      - Go to https://huggingface.co/TheBloke/Mistral-7B-Instruct-v0.2-GGUF
      - Download the file named `mistral-7b-instruct-v0.2.Q4_K_M.gguf`
      - Place the downloaded file in `api\models\mistral\`

From `chatbot-core/` with the environment active, run `python -m uvicorn api.main:app --reload`.
When `llama-cpp-python` is installed, the default configuration requires the model file at startup.
Without the package, the local provider is disabled.

## Automatic setup

Run Make commands from the repository root in a POSIX shell. On Windows, use [WSL2](windows.md).

To avoid running all the steps each time, we have provided a target in the `Makefile` to automate the setup process.

To run it:

```bash
make setup-backend
```

For a new CPU-only environment, use the following command.

```bash
make setup-backend IS_CPU_REQ=1
```

Set `PYTHON` to the installed interpreter when creating the environment. For Python 3.13, replace `python3.12` with `python3.13` in this example.

```bash
make setup-backend PYTHON=python3.12
```

This target does not install the local model or its native bindings.

### What does `setup-backend` do?

The `setup-backend` Makefile target prepares the Python backend by:

- Creating a virtual environment in `chatbot-core/venv`
- Installing backend dependencies from `requirements.txt`
  (or `requirements-cpu.txt` when `IS_CPU_REQ=1` is set)

`make api`, `make dev-lite` and `make run-backend-tests` run this target automatically.
If `chatbot-core/venv` already exists, Make skips both steps, even after an interrupted install.
Changing `PYTHON` or `IS_CPU_REQ` only affects a new environment.

To retry a failed install with the same interpreter, run
`chatbot-core/venv/bin/python -m pip install -r chatbot-core/requirements.txt`
from the repository root, substituting `requirements-cpu.txt` for a CPU setup.
To change interpreters, deactivate the environment, move it aside and rerun setup.
`make clean` removes both the environment and `frontend/node_modules`.

## Running without a local LLM model (test mode)

With `llama-cpp-python` installed, the backend loads a local GGUF model on startup.
For contributors who do not need local inference, a test configuration
is available.

The backend includes a `config-testing.yml` file that disables local
LLM loading. This configuration is activated when the
`PYTEST_VERSION` environment variable is set.

Example:

```bash
PYTEST_VERSION=1 make api
```

## Production Hardening: CORS

The shipped `chatbot-core/api/config/config.yml` sets:

```yaml
cors:
  allowed_origins:
    - "*"
```

The wildcard is intended for local development only. **Before exposing the
API beyond `localhost`, restrict `allowed_origins` to the Jenkins instance
origin(s) that should be allowed to call the chatbot API.**

Leaving `*` in production allows any website a logged-in user visits to
make cross-origin requests to the chatbot endpoints in that user's browser
context (CSRF-style abuse, chat history exfiltration). This is OWASP
[A05:2021 Security Misconfiguration](https://owasp.org/Top10/A05_2021-Security_Misconfiguration/).

### Example

Edit `chatbot-core/api/config/config.yml`:

```yaml
cors:
  allowed_origins:
    - "http://localhost:8080"        # local Jenkins
    - "https://jenkins.example.com"  # production Jenkins origin
```

Restart the API after changing the config.

## Common Troubleshooting

This section covers common issues encountered during setup, especially when installing
dependencies that require native compilation (e.g. `llama-cpp-python`).

---

### llama-cpp-python fails to install

**Symptoms**

- `pip install llama-cpp-python` fails
- Errors mentioning `cmake`, `gcc`, or “failed building wheel”

**Cause**
`llama-cpp-python` requires a working C/C++ toolchain and CMake to build native extensions.

**Solution**

For Linux (Ubuntu/Debian):

```bash
sudo apt install build-essential cmake
pip install llama-cpp-python
```

For macOS:

```bash
brew install cmake
pip install llama-cpp-python
```
