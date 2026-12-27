import { createBotMessage, fetchSessionHistory } from "../api/chatbot";
import { CHATBOT_API_TIMEOUTS_MS } from "../config";
import { type ChatSession } from "../model/ChatSession";
import { type Message } from "../model/Message";
import { HISTORY_ERROR, type SessionHistory } from "../model/SessionHistory";

export const HISTORY_POLL_INTERVAL_MS = 2000;

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Polls the history of a session until no reply is being generated.
 *
 * @param sessionId - The session id of the chat
 * @param signal - Signal used to stop waiting
 * @returns The stored messages, or null if the session no longer exists or the
 * wait was stopped or timed out
 */
export const waitForCompletedHistory = async (
  sessionId: string,
  signal: AbortSignal,
): Promise<SessionHistory["messages"] | null> => {
  const deadline = Date.now() + CHATBOT_API_TIMEOUTS_MS.GENERATE_MESSAGE;

  while (!signal.aborted && Date.now() < deadline) {
    const result = await fetchSessionHistory(sessionId, signal);

    if (result === HISTORY_ERROR.NOT_FOUND) {
      return null;
    }
    if (result !== HISTORY_ERROR.UNAVAILABLE && !result.generating) {
      return result.messages;
    }
    await wait(HISTORY_POLL_INTERVAL_MS);
  }

  return null;
};

/**
 * Waits for the reply to a request that was interrupted by a page load.
 *
 * @param session - The restored session, with its pending request
 * @param signal - Signal used to stop waiting
 * @returns The reply, or null if there is none, for example because the
 * generation failed
 */
export const waitForInterruptedReply = async (
  session: ChatSession,
  signal: AbortSignal,
): Promise<Message | null> => {
  const history = await waitForCompletedHistory(session.id, signal);
  const reply = history && findNewReply(session, history);
  return reply === null ? null : createBotMessage(reply);
};

/**
 * Finds the reply to the pending request in the backend history.
 * Failed requests are not in the history, so the latest match can be an older
 * reply to the same question. It is only new if the history has it more often
 * than the chat already shows it.
 */
const findNewReply = (
  session: ChatSession,
  history: SessionHistory["messages"],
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
