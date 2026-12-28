import fetchMock from "jest-fetch-mock";
import {
  ANALYZE_BUILD_MESSAGE,
  ANALYZE_BUILD_INPUT_PREFIX,
  fetchBuildLog,
  getBuildUrl,
  getConsoleLogContext,
  removeLogContext,
  buildDisplayedMessage,
} from "../utils/buildFailureAnalysis";

describe("buildFailureAnalysis utils", () => {
  describe("constants", () => {
    it("has the correct constant message values", () => {
      expect(ANALYZE_BUILD_MESSAGE).toBe("Analyze this Jenkins Build Failure.");
      expect(ANALYZE_BUILD_INPUT_PREFIX).toBe(
        "Analyze this Jenkins Build Failure.\n\n",
      );
    });
  });

  describe("getConsoleLogContext", () => {
    afterEach(() => {
      document.body.innerHTML = "";
    });

    it("returns text content when pre.console-output element is present", () => {
      const pre = document.createElement("pre");
      pre.className = "console-output";
      pre.textContent = "BUILD FAILED: compilation error";
      document.body.appendChild(pre);

      expect(getConsoleLogContext()).toBe("BUILD FAILED: compilation error");
    });

    it("returns empty string when pre.console-output is not present", () => {
      expect(getConsoleLogContext()).toBe("");
    });

    it("returns empty string when pre.console-output has null textContent", () => {
      const pre = document.createElement("pre");
      pre.className = "console-output";
      jest
        .spyOn(pre, "textContent", "get")
        .mockReturnValue(null as unknown as string);
      document.body.appendChild(pre);

      expect(getConsoleLogContext()).toBe("");
    });

    it("returns the complete lines in the last 5 MB of a longer page", () => {
      const lastLines = "y".repeat(5 * 1024 * 1024 - 10);
      const pre = document.createElement("pre");
      pre.className = "console-output";
      pre.textContent = `first line\n${lastLines}`;
      document.body.appendChild(pre);

      expect(getConsoleLogContext() === lastLines).toBe(true);
    });
  });

  describe("fetchBuildLog", () => {
    const LOG_URL =
      "http://localhost/job/shop/job/main/42/logText/progressiveText";

    /** Answers like Jenkins, which sends a log from the given byte on. */
    const mockLog = (log: string) =>
      fetchMock.mockResponse(async ({ url }) => ({
        body: log.slice(Number(new URL(url).searchParams.get("start"))),
        headers: { "X-Text-Size": String(log.length) },
      }));

    beforeEach(() => {
      fetchMock.resetMocks();
      window.history.pushState({}, "", "/job/shop/job/main/42/console");
      document.body.innerHTML = `<pre class="console-output">end of the log</pre>`;
    });

    afterEach(() => {
      document.body.innerHTML = "";
      window.history.pushState({}, "", "/");
    });

    it("reads the whole log, with an early error that is not on the console page", async () => {
      const log = `[ERROR] early\n${"x".repeat(200_000)}\nend of the log`;
      mockLog(log);

      await expect(fetchBuildLog()).resolves.toBe(log);
      expect(fetchMock.mock.calls).toEqual([
        [`${LOG_URL}?start=0`, { method: "HEAD", credentials: "same-origin" }],
        [`${LOG_URL}?start=0`, { credentials: "same-origin" }],
      ]);
    });

    it.each([
      ["a log of exactly 5 MB", 0, "first line\n"],
      ["a log that is one byte longer, without the line that is cut", 1, ""],
    ])("reads %s", async (_, extraBytes, firstLine) => {
      const size = 5 * 1024 * 1024 + extraBytes;
      const rest = "y".repeat(size - "first line\n".length);
      mockLog(`first line\n${rest}`);

      const log = await fetchBuildLog();

      expect(log === firstLine + rest).toBe(true);
      expect(fetchMock.mock.calls[1][0]).toBe(`${LOG_URL}?start=${extraBytes}`);
    });

    it("leaves out a single line that is longer than 5 MB", async () => {
      mockLog("x".repeat(5 * 1024 * 1024 + 1));

      // The console page has the end of the same line, so it is not used either.
      await expect(fetchBuildLog()).resolves.toBe("");
    });

    it.each([
      [
        "has no access",
        () =>
          fetchMock.mockResponse("Access Denied", {
            status: 403,
            headers: { "X-Text-Size": "100" },
          }),
      ],
      ["gets no answer", () => fetchMock.mockReject(new Error("offline"))],
      ["gets an empty log", () => mockLog("")],
    ])("uses the console page if the browser %s", async (_, mock) => {
      mock();

      await expect(fetchBuildLog()).resolves.toBe("end of the log");
    });

    it.each([
      ["missing", {}],
      ["empty", { "X-Text-Size": "" }],
      ["not a number", { "X-Text-Size": "unknown" }],
      ["negative", { "X-Text-Size": "-1" }],
    ])("does not load the log if its size is %s", async (_, headers) => {
      fetchMock.mockResponse("the whole log", { headers });

      await expect(fetchBuildLog()).resolves.toBe("end of the log");
      expect(fetchMock.mock.calls).toEqual([
        [`${LOG_URL}?start=0`, { method: "HEAD", credentials: "same-origin" }],
      ]);
    });

    it.each([
      "/jenkins/job/shop/42/console",
      "/jenkins/job/shop/42/console/",
      "/jenkins/job/shop/42/consoleFull",
    ])("knows the build of %s", (path) => {
      window.history.pushState({}, "", path);

      expect(getBuildUrl()).toBe("http://localhost/jenkins/job/shop/42");
    });
  });

  describe("removeLogContext", () => {
    it("removes log context from message and trims remaining whitespace", () => {
      const message = "Please check this error: \nStack trace line 1";
      const logContext = "Stack trace line 1";
      expect(removeLogContext(message, logContext)).toBe(
        "Please check this error:",
      );
    });

    it("returns the original message if logContext is undefined or empty", () => {
      expect(removeLogContext("Hello world")).toBe("Hello world");
      expect(removeLogContext("Hello world", undefined)).toBe("Hello world");
      expect(removeLogContext("Hello world", "")).toBe("Hello world");
    });
  });

  describe("buildDisplayedMessage", () => {
    it("returns message without log when logContext is missing or empty", () => {
      expect(buildDisplayedMessage("Check this issue")).toBe(
        "Check this issue",
      );
      expect(buildDisplayedMessage("Check this issue", "")).toBe(
        "Check this issue",
      );
    });

    it("formats message with logContext when message has additional text", () => {
      const log = "FATAL: OutOfMemoryError";
      const fullMessage = `What happened?\n\n${log}`;
      const result = buildDisplayedMessage(fullMessage, log);
      expect(result).toBe(`What happened?\n\n${log}`);
    });

    it("falls back to ANALYZE_BUILD_MESSAGE when message becomes empty after removing logContext", () => {
      const log = "FATAL: OutOfMemoryError";
      const result = buildDisplayedMessage(log, log);
      expect(result).toBe(`${ANALYZE_BUILD_MESSAGE}\n\n${log}`);
    });
  });
});
