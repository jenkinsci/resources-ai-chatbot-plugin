export const ANALYZE_BUILD_MESSAGE = "Analyze this Jenkins Build Failure.";
/** Sent when files are attached without a message. */
export const ANALYZE_FILES_MESSAGE = "Please analyze the attached file(s).";
export const ANALYZE_BUILD_INPUT_PREFIX = `${ANALYZE_BUILD_MESSAGE}\n\n`;

// The same limit as for an uploaded text file.
const MAX_LOG_BYTES = 5 * 1024 * 1024;

// The end of a long log starts in the middle of a line. This line is left out,
// because half a secret in it would not be redacted.
const dropCutLine = (log: string): string => log.replace(/^[^\n]*\n?/, "");

export const getConsoleLogContext = (): string => {
  const consoleElement = document.querySelector("pre.console-output");
  const log = consoleElement?.textContent ?? "";

  // The page "Full Log" has all of it.
  return log.length > MAX_LOG_BYTES
    ? dropCutLine(log.slice(-MAX_LOG_BYTES))
    : log;
};

/**
 * Returns the address of the build whose console page is open. A long log has a
 * second page, "Full Log".
 */
export const getBuildUrl = (): string =>
  window.location.origin +
  window.location.pathname.replace(/\/console(Full)?\/?$/, "");

/**
 * Reads the log of the open build from Jenkins.
 *
 * The console page only has the last 150 KB of it, so errors further up are
 * missing there. The page is still used if Jenkins does not send the log or its
 * size.
 *
 * @returns The log, or the complete lines in its last 5 MB if it is longer
 */
export const fetchBuildLog = async (): Promise<string> => {
  const logUrl = `${getBuildUrl()}/logText/progressiveText`;
  const options: RequestInit = { credentials: "same-origin" };

  try {
    const { headers } = await fetch(`${logUrl}?start=0`, {
      ...options,
      method: "HEAD",
    });
    const size = headers.get("X-Text-Size") ?? "";
    // Without the size, the next request could load a log of any length.
    if (!/^\d+$/.test(size)) return getConsoleLogContext();

    const start = Math.max(0, Number(size) - MAX_LOG_BYTES);
    const response = await fetch(`${logUrl}?start=${start}`, options);
    const log = response.ok ? await response.text() : "";
    if (!log) return getConsoleLogContext();

    return start > 0 ? dropCutLine(log) : log;
  } catch {
    return getConsoleLogContext();
  }
};

export const removeLogContext = (
  message: string,
  logContext?: string,
): string => (logContext ? message.replace(logContext, "").trim() : message);

export const buildDisplayedMessage = (
  message: string,
  logContext?: string,
): string => {
  const messageWithoutLog = removeLogContext(message, logContext);

  return logContext
    ? `${messageWithoutLog || ANALYZE_BUILD_MESSAGE}\n\n${logContext}`
    : messageWithoutLog;
};
