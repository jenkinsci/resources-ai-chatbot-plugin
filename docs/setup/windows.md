# Windows/WSL2 Setup Guide for Local Development

This guide walks Windows users through setting up the Resources AI Chatbot Plugin
for local development using WSL2 (Windows Subsystem for Linux).

For official WSL2 documentation, refer to:
https://learn.microsoft.com/en-us/windows/wsl/install

## Prerequisites

- Windows 10 (build 19041+) or Windows 11
- At least 8 GB RAM recommended

## Step 1 — Install WSL2

Open PowerShell as Administrator and run:
```powershell
wsl --install -d Ubuntu-26.04
```

This command installs WSL2 with Ubuntu 26.04 LTS.

**Restart your PC** after this completes.

After restart, Ubuntu 26.04 will open automatically and ask you to create a username
and password. Complete that setup before proceeding.

To verify WSL2 is installed correctly, open PowerShell and run:
```powershell
wsl --list --verbose
```

Expected output:
NAME      STATE           VERSION

Ubuntu-26.04    Running         2


Make sure `VERSION` shows `2`. If it shows `1`, use the exact
distribution name listed in the `NAME` column of `wsl --list --verbose`.

For example, if your distribution is named `Ubuntu-26.04`, run:

```powershell
wsl --set-version Ubuntu-26.04 2
```

If your distribution is named `Ubuntu`, use `wsl --set-version Ubuntu 2` instead.

## Step 2 — Verify Ubuntu is Running

Before installing dependencies, confirm you are inside the Ubuntu terminal.
Open Ubuntu 26.04 from the Windows Start menu. Your prompt should look like:
yourname@DESKTOP-XXXXX:~$

If you see `PS C:\Users\...` you are in PowerShell — close it and open Ubuntu instead.

## Step 3 — Install System Dependencies

Ubuntu 26.04 ships Python 3.14, which the pinned dependencies do not support yet.
Add the [deadsnakes PPA](https://launchpad.net/~deadsnakes/+archive/ubuntu/ppa),
which provides Python 3.12:
```bash
sudo apt update
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:deadsnakes/ppa
```

Install the required build tools:
```bash
sudo apt install -y make cmake gcc g++ python3.12 python3.12-venv python3.12-dev
```

Verify the installations:
```bash
# Verify cmake
cmake --version

# Verify gcc
gcc --version

# Verify Python 3.12
python3.12 --version
```

## Step 4 — Install Java 17

Install OpenJDK 17:
```bash
sudo apt install -y openjdk-17-jdk
```

Verify Java is installed correctly:
```bash
java -version
```

Expected output:
openjdk version "17.x.x" ...

## Step 5 — Install Maven 3.9.6 or later

Check `mvn -version` first. If Maven is missing or older than 3.9.6, install it manually.

First, set the version as a variable so it only needs to be updated here if the
version changes in the future:
```bash
MAVEN_VERSION=3.9.9
```

Download Maven:
```bash
wget https://archive.apache.org/dist/maven/maven-3/${MAVEN_VERSION}/binaries/apache-maven-${MAVEN_VERSION}-bin.tar.gz
```

Extract the archive:
```bash
tar -xzf apache-maven-${MAVEN_VERSION}-bin.tar.gz
```

Move it to /opt:
```bash
sudo mv apache-maven-${MAVEN_VERSION} /opt/maven
```

Add Maven to your PATH so it is available in every terminal session:
```bash
echo 'export PATH=/opt/maven/bin:$PATH' >> ~/.bashrc
source ~/.bashrc
```

Verify Maven and Java versions:
```bash
mvn -version
```

Expected output:
```text
Apache Maven 3.9.9 (...)
Java version: 17.x.x
```

## Step 6 — Clone the Repository

Clone the repository inside WSL, not on the Windows filesystem:
```bash
cd ~
git clone https://github.com/jenkinsci/resources-ai-chatbot-plugin.git
cd resources-ai-chatbot-plugin
```

> ⚠️ Do NOT clone into `/mnt/c/...` (your Windows drive). Always work inside
> the WSL home directory (`~`) to avoid filesystem permission and performance issues.

## Step 7 — Start the Backend

From the repository root, start the FastAPI backend in the first Ubuntu
terminal:

```bash
make api PYTHON=python3.12
```

`PYTHON` selects the version used to create `chatbot-core/venv`. Once the virtual
environment exists, `make api` is enough. If it was created with another Python
version, deactivate it and move it aside before rerunning setup.

The default backend URL is `http://localhost:8000`.

> **Note:** These steps start the backend without a local LLM. `llama-cpp-python`
> is commented out in the requirements files and the model is not downloaded, so
> local chat completions won't work. To enable them, run `pip install llama-cpp-python`
> inside `chatbot-core/venv` and download the model as described in the
> [setup guide](README.md#installation-guide-for-linux). Alternatively, use a hosted
> provider as described in the [third-party provider guide](../chatbot-core/litellm.md).

## Step 8 — Run the Jenkins Plugin

Open a second Ubuntu terminal and start Jenkins with the plugin loaded:
```bash
mvn hpi:run -Dchangelist=-SNAPSHOT -Dhost=0.0.0.0
```

- `-Dchangelist=-SNAPSHOT` resolves the version variable in pom.xml
- `-Dhost=0.0.0.0` binds Jenkins to all interfaces so it is reachable from Windows browser

Wait for this line before opening the browser:
Jenkins is fully up and running

## Step 9 — Open Jenkins in Browser

Open a third Ubuntu terminal (leave the backend and Jenkins terminals running), then run:
```bash
explorer.exe "http://localhost:8080/jenkins"
```

This opens your Windows browser pointing to the Jenkins instance running inside WSL.

## Common Errors and Fixes

### `Unknown packaging: hpi`
[ERROR] Unknown packaging: hpi @ io.jenkins.plugins:resources-ai-chatbot:${changelist}

**Fix:** Pass the changelist flag explicitly:
```bash
mvn hpi:run -Dchangelist=-SNAPSHOT -Dhost=0.0.0.0
```

### `version can neither be null, empty nor blank`

**Fix:** Do not use `-Dchangelist=` (empty value). Use `-Dchangelist=-SNAPSHOT` instead.

### `sudo is disabled on this machine`

You are in PowerShell, not WSL. Open the Ubuntu app from the Windows Start menu.

### `winget is not recognized`

Your Windows version may not have winget pre-installed. Use WSL2 instead
rather than installing dependencies natively on Windows.

### Browser shows `ERR_EMPTY_RESPONSE` on `localhost:8080`

Make sure you started Jenkins with `-Dhost=0.0.0.0` and open the browser
using `explorer.exe` from inside the WSL terminal, not from PowerShell.

## Notes

- Always run Maven and Git commands inside WSL, never in PowerShell
- Keep the Jenkins terminal running while you work — do not press Enter
  accidentally as this triggers a redeploy
- The repo must be cloned inside WSL (`~/`) not on the Windows filesystem (`/mnt/c/`)
