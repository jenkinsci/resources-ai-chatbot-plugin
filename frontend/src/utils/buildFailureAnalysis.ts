export const ANALYZE_BUILD_MESSAGE = "Analyze this Jenkins Build Failure.";
export const ANALYZE_BUILD_INPUT_PREFIX = `${ANALYZE_BUILD_MESSAGE}\n\n`;

// The same limit as for an uploaded text file.
const MAX_LOG_BYTES = 5 * 1024 * 1024;

export const getConsoleLogContext = (): string => {
  const consoleElement = document.querySelector("pre.console-output");

  return consoleElement?.textContent ?? "";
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
 * missing there. The page is still used if Jenkins does not send the log.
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
    const size = Number(headers.get("X-Text-Size"));
    const start = Math.max(0, size - MAX_LOG_BYTES);
    const response = await fetch(`${logUrl}?start=${start}`, options);
    const log = response.ok ? await response.text() : "";
    // A longer log starts in the middle of a line. The console page leaves this
    // line out too. Half a secret in it would not be redacted.
    const completeLines = start > 0 ? log.slice(log.indexOf("\n") + 1) : log;

    return completeLines || getConsoleLogContext();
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
