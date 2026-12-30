/**
 * The messages the backend stored for a session.
 */
export interface SessionHistory {
  messages: { role: string; content: string }[];
  /** Whether a reply is still being generated. */
  generating: boolean;
}

/**
 * Reasons why the history of a session could not be loaded.
 */
export const HISTORY_ERROR = {
  /** The session no longer exists. */
  NOT_FOUND: "not-found",
  /** The backend could not be reached or returned an error. */
  UNAVAILABLE: "unavailable",
} as const;

export type HistoryError = (typeof HISTORY_ERROR)[keyof typeof HISTORY_ERROR];
