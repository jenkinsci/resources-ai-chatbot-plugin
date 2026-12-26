import { createBotMessage, fetchSessionHistory } from "../api/chatbot";
import { CHATBOT_API_TIMEOUTS_MS } from "../config";
import { type ChatSession } from "../model/ChatSession";
import { type Message } from "../model/Message";

export const HISTORY_POLL_INTERVAL_MS = 2000;

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Waits for the reply to a request that was interrupted by a page load.
 * The backend keeps generating it, so its history is polled until it is done.
 *
 * @param session - The restored session, with its pending request
 * @param signal - Signal used to stop waiting
 * @returns The reply, or null if there is none (generation failed, the session
 * no longer exists, or the wait was stopped or timed out)
 */
export const waitForInterruptedReply = async (
  session: ChatSession,
  signal: AbortSignal,
): Promise<Message | null> => {
  const deadline = Date.now() + CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE;

  while (!signal.aborted && Date.now() < deadline) {
    const result = await fetchSessionHistory(session.id, signal);

    if (result === "not-found") {
      return null;
    }
    if (result !== "unavailable" && !result.generating) {
      const reply = findNewReply(session, result.messages);
      return reply === null ? null : createBotMessage(reply);
    }
    await wait(HISTORY_POLL_INTERVAL_MS);
  }

  return null;
};

/**
 * Finds the reply to the pending request in the backend history.
 * Failed requests are not in the history, so the latest match can be an older
 * reply to the same question. It is only new if the history has it more often
 * than the chat already shows it.
 */
const findNewReply = (
  session: ChatSession,
  history: { role: string; content: string }[],
): string | null => {
  const request = session.pendingRequest;
  if (!request) {
    return null;
  }

  // The backend appends the names of uploaded files to the stored message.
  const requestIndex = history
    .map(
      ({ role, content }) =>
        role === "human" &&
        (content === request ||
          content.startsWith(`${request}\n[Attached files: `)),
    )
    .lastIndexOf(true);
  const reply = history[requestIndex + 1];
  if (requestIndex === -1 || reply?.role !== "ai") {
    return null;
  }

  const timesInHistory = history.filter(
    ({ role, content }) => role === "ai" && content === reply.content,
  ).length;
  const timesShown = session.messages.filter(
    ({ sender, text }) => sender === "jenkins-bot" && text === reply.content,
  ).length;

  return timesInHistory > timesShown ? reply.content : null;
};
