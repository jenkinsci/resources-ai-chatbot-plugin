"""Check that each Jenkins incident recovers with its own fix and with no other."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPException
from http.cookiejar import CookieJar
from itertools import zip_longest
import json
from pathlib import Path
import subprocess
import sys
from threading import Event
import time
from typing import Any, NamedTuple
from urllib import request
from uuid import uuid4
from xml.sax.saxutils import escape

INCIDENTS_DIR = Path(__file__).resolve().parent
IMAGE = "resources-ai-chatbot-incidents"
JOB = "app-tests"
START_TIMEOUT_SECONDS = 240
BUILD_TIMEOUT_SECONDS = 120
STOP = Event()


class Build(NamedTuple):
    """Result and console text of one finished build."""

    result: str
    console: str

    @property
    def last_error(self) -> str:
        """Return the last error line of the console, or an empty string."""
        errors = [line for line in self.console.splitlines() if line.startswith("ERROR: ")]
        return errors[-1] if errors else ""


class Run(NamedTuple):
    """The build of a case before and after one fix was applied."""

    case: str
    fix: str
    before: Build
    after: Build


def docker(*args: str) -> str:
    """
    Run a Docker command.

    Args:
        *args (str): Docker CLI arguments.

    Returns:
        str: Standard output of the command.
    """
    # In its own session, so Ctrl-C can't stop the cleanup
    return subprocess.run(
        ["docker", *args],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=60,
        start_new_session=True,
    ).stdout.strip()


def wait_for(what: str, probe: Callable[[], Any], timeout: int) -> Any:
    """
    Call a probe until it returns a value.

    Args:
        what (str): Description used in the timeout error.
        probe (Callable[[], Any]): Function that returns None until it is ready.
        timeout (int): Seconds to wait.

    Returns:
        Any: First value returned by the probe.

    Raises:
        TimeoutError: If the probe is not ready in time.
        RuntimeError: If another run failed or the check was interrupted.
    """
    last_error = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if STOP.wait(0.5):
            raise RuntimeError(f"Stopped while waiting for {what}")
        try:
            value = probe()
        except (OSError, HTTPException, ValueError) as exc:
            last_error = exc
            continue
        if value is not None:
            return value
    raise TimeoutError(f"{what} not ready after {timeout}s, last error: {last_error}")


class Jenkins:
    """Small client for the one job of a disposable controller."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.builds = 0
        self.headers: dict[str, str] = {}
        self.opener = request.build_opener(
            request.ProxyHandler({}), request.HTTPCookieProcessor(CookieJar())
        )

    def call(self, path: str, body: str | None = None) -> str:
        """
        Send a GET request, or a POST request if there is a body.

        Args:
            path (str): Path on the controller, beginning with a slash.
            body (str | None): XML to send, or an empty string for a bare POST.

        Returns:
            str: Response text.
        """
        call = request.Request(
            self.url + path,
            data=None if body is None else body.encode("utf-8"),
            headers={**self.headers, "Content-Type": "application/xml"},
        )
        with self.opener.open(call, timeout=30) as response:
            return response.read().decode("utf-8")

    def connect(self) -> None:
        """Wait until the controller is up, then get the token it needs for a POST."""
        crumb = wait_for(
            "Jenkins",
            lambda: json.loads(self.call("/crumbIssuer/api/json")),
            START_TIMEOUT_SECONDS,
        )
        self.headers[crumb["crumbRequestField"]] = crumb["crumb"]

    def build(self, pipeline: str) -> Build:
        """
        Save the Pipeline in the job and build it.

        Args:
            pipeline (str): Pipeline script.

        Returns:
            Build: The finished build.
        """
        config = (
            "<flow-definition>"
            '<definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition">'
            f"<script>{escape(pipeline)}</script><sandbox>true</sandbox>"
            "</definition></flow-definition>"
        )
        self.call(f"/job/{JOB}/config.xml" if self.builds else f"/createItem?name={JOB}", config)
        self.call(f"/job/{JOB}/build?delay=0sec", "")
        self.builds += 1

        def finished() -> Build | None:
            # One request, because the build can finish between two
            console = self.call(f"/job/{JOB}/{self.builds}/consoleText")
            _, marker, result = console.rpartition("\nFinished: ")
            return Build(result.strip(), console) if marker and result.endswith("\n") else None

        return wait_for(f"build {self.builds}", finished, BUILD_TIMEOUT_SECONDS)


@contextmanager
def fresh_jenkins() -> Iterator[Jenkins]:
    """
    Start a controller with an empty home and remove it afterwards.

    Yields:
        Jenkins: Client for the running controller.
    """
    container = f"{IMAGE}-{uuid4().hex}"
    try:
        docker("run", "-d", "--name", container, "-p", "127.0.0.1::8080", IMAGE)
        jenkins = Jenkins("http://" + docker("port", container, "8080").splitlines()[0])
        jenkins.connect()
        yield jenkins
    finally:
        docker("rm", "-f", "-v", container)


def render(template: str, settings: dict[str, str]) -> str:
    """
    Fill the placeholders of the Pipeline.

    Args:
        template (str): Pipeline with @NAME@ placeholders.
        settings (dict[str, str]): Value of each placeholder.

    Returns:
        str: Pipeline script.
    """
    for name, value in settings.items():
        template = template.replace(f"@{name}@", value)
    return template


def run_case(spec: dict[str, Any], template: str, case: str, fix: str) -> Run:
    """
    Build a case on a fresh controller, apply one fix and build it again.

    Args:
        spec (dict[str, Any]): Content of cases.json.
        template (str): Pipeline with placeholders.
        case (str): Name of the case.
        fix (str): Name of the fix.

    Returns:
        Run: The builds before and after the fix.
    """
    settings = spec["cases"][case]["settings"]
    with fresh_jenkins() as jenkins:
        before = jenkins.build(render(template, settings))
        after = jenkins.build(render(template, {**settings, **spec["fixes"][fix]}))
    return Run(case, fix, before, after)


def find_problems(spec: dict[str, Any], runs: list[Run]) -> list[str]:
    """
    Compare the runs with the answers in cases.json.

    Args:
        spec (dict[str, Any]): Content of cases.json.
        runs (list[Run]): One run for each case and fix.

    Returns:
        list[str]: What did not go as expected, empty if the pair holds.
    """
    problems = []
    for run in runs:
        name = f"{run.case} + {run.fix}"
        if run.before.result != "FAILURE" or not run.before.last_error.startswith(spec["error"]):
            problems.append(f"{name}: the incident did not happen before the fix")
        if run.fix == spec["cases"][run.case]["fixed_by"]:
            if run.after.result != "SUCCESS":
                problems.append(f"{name}: the right fix did not recover the build")
        elif run.after.result == "SUCCESS":
            problems.append(f"{name}: the wrong fix recovered the build")
        elif run.after.result != "FAILURE" or not run.after.last_error.startswith(spec["error"]):
            problems.append(f"{name}: the build failed for another reason after the wrong fix")

    first, second = ({run.case: run.before for run in runs}[case] for case in spec["cases"])
    if first.last_error != second.last_error:
        problems.append("the two cases do not end with the same error")
    lines = zip_longest(first.console.splitlines(), second.console.splitlines())
    different = sum(1 for left, right in lines if left != right)
    if different != 1:
        problems.append(f"the two consoles differ in {different} lines instead of 1")
    return problems


def main() -> int:
    """
    Try every fix on every case and report the result.

    Returns:
        int: Process exit code.
    """
    spec = json.loads((INCIDENTS_DIR / "cases.json").read_text(encoding="utf-8"))
    template = (INCIDENTS_DIR / "Jenkinsfile").read_text(encoding="utf-8")
    subprocess.run(["docker", "build", "-t", IMAGE, str(INCIDENTS_DIR / "jenkins")], check=True)

    pairs = [(case, fix) for case in spec["cases"] for fix in spec["fixes"]]
    with ThreadPoolExecutor(len(pairs)) as executor:
        futures = [executor.submit(run_case, spec, template, case, fix) for case, fix in pairs]
        try:
            runs = [future.result() for future in futures]
        except BaseException:
            STOP.set()
            raise

    for run in runs:
        print(f"{run.case} + {run.fix}: {run.before.result} -> {run.after.result}")
    problems = find_problems(spec, runs)
    for problem in problems:
        print(f"PROBLEM: {problem}")
    if not problems:
        print("Each case recovers with its own fix only.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
