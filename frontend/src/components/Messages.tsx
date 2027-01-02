import removeMd from "remove-markdown";
import { memo, useEffect, useRef, useState } from "react";
import { type Message, type FileAttachment } from "../model/Message";
import { chatbotStyles } from "../styles/styles";
import { getChatbotText } from "../data/chatbotTexts";
import { LoadingDots } from "./LoadingDots";
import { MessageRow } from "./MessageRow";
import { CodeBlock } from "./CodeBlock";

/**
 * Splits message text into plain text and fenced code blocks.
 */
interface MessageSegment {
  type: "text" | "code";
  content: string;
  language?: string;
}

const parseMessageSegments = (text: string): MessageSegment[] => {
  const segments: MessageSegment[] = [];
  const fencePattern =
    /^((?:[ \t]{0,3}>[ \t]?)*)([ \t]*(?:(?:[-+*]|\d{1,9}[.)])[ \t]+)?)(`{3,}|~{3,})(.*)$/;
  const inlinePattern = /(?<!`)(`{3,})([\w-]*)(.*?)(?<!`)\1(?!`)/g;
  let opening: {
    start: number;
    marker: string;
    quoteDepth: number;
    listIndent: number;
    lines: string[];
    language: string;
  } | null = null;
  let lastIndex = 0;

  const appendBlock = (
    start: number,
    end: number,
    language: string,
    content: string,
  ) => {
    if (start > lastIndex) {
      segments.push({ type: "text", content: text.slice(lastIndex, start) });
    }
    segments.push({ type: "code", language, content });
    lastIndex = end;
  };

  for (const { 0: rawLine, index: start } of text.matchAll(
    /[^\r\n]*(?:\r\n|\r|\n|$)/g,
  )) {
    const line = rawLine.replace(/(?:\r\n|\r|\n)$/, "");
    const fence = fencePattern.exec(line);
    const quoteDepth = (fence?.[1].split(">").length ?? 1) - 1;
    const marker = fence?.[3];
    const info = fence?.[4].trim();
    if (opening) {
      if (
        marker?.startsWith(opening.marker) &&
        !info &&
        !fence?.[2].trim() &&
        quoteDepth === opening.quoteDepth
      ) {
        appendBlock(
          opening.start,
          start + rawLine.length,
          opening.language,
          opening.lines.join(""),
        );
        opening = null;
        continue;
      }
      // Remove Markdown containers only. Preserve the original code and EOLs.
      let content = rawLine;
      for (let depth = 0; depth < opening.quoteDepth; depth++) {
        const prefix = /^[ \t]{0,3}>[ \t]?/.exec(content);
        if (!prefix) break;
        content = content.slice(prefix[0].length);
      }
      if (
        opening.listIndent &&
        content.startsWith(" ".repeat(opening.listIndent))
      ) {
        content = content.slice(opening.listIndent);
      }
      opening.lines.push(content);
    } else if (
      fence &&
      marker &&
      !(marker.startsWith("`") && info?.includes("`"))
    ) {
      opening = {
        start: fence[2].trim()
          ? start + fence[1].length + fence[2].trimEnd().length
          : start,
        marker,
        quoteDepth,
        listIndent: fence[2].trim() ? fence[2].length : 0,
        lines: [],
        language: info?.split(/\s+/, 1)[0] ?? "",
      };
    } else {
      // Earlier chat messages may contain a complete fence on one line.
      for (const match of line.matchAll(inlinePattern)) {
        const blockStart = start + match.index;
        appendBlock(
          blockStart,
          blockStart + match[0].length,
          match[2],
          match[3],
        );
      }
    }
  }

  if (lastIndex < text.length) {
    segments.push({
      type: "text",
      content: text.slice(lastIndex),
    });
  }

  return segments.length > 0 ? segments : [{ type: "text", content: text }];
};

/**
 * Removes Markdown formatting from a reply, but keeps inline code as written.
 * Placeholders like `<job-name>` would otherwise be removed as HTML tags.
 */
const removeMarkdown = (text: string): string => {
  const inlineCode: string[] = [];
  const masked = text.replace(
    /(?<!`)(`{1,2})(?!`)([^`\n]+)\1(?!`)/g,
    (_, _ticks, code) => `\uF000${inlineCode.push(code) - 1}\uF001`,
  );
  return removeMd(masked).replace(
    /\uF000(\d+)\uF001/g,
    (_, index) => inlineCode[Number(index)],
  );
};

/**
 * Props for the Messages component.
 */
export interface MessagesProps {
  messages: Message[];
  isLoading: boolean;
  loadingStatus: string | null;
  onSendPrompt?: (prompt: string) => void;
}

/**
 * Formats file size in human-readable format.
 */
const formatFileSize = (bytes: number): string => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

/**
 * Renders a file attachment display.
 */
const FileAttachmentDisplay: React.FC<{ file: FileAttachment }> = ({
  file,
}) => {
  if (file.type === "image" && file.previewUrl) {
    return (
      <div style={chatbotStyles.fileAttachmentContainer}>
        <img
          src={file.previewUrl}
          alt={file.filename}
          style={chatbotStyles.imagePreview}
        />
        <div style={chatbotStyles.fileAttachmentInfo}>
          <span style={chatbotStyles.fileAttachmentName}>{file.filename}</span>
          <span style={chatbotStyles.fileAttachmentSize}>
            {formatFileSize(file.size)}
          </span>
        </div>
      </div>
    );
  }

  return (
    <div style={chatbotStyles.fileAttachmentContainer}>
      <div style={chatbotStyles.textFileIcon}>📄</div>
      <div style={chatbotStyles.fileAttachmentInfo}>
        <span style={chatbotStyles.fileAttachmentName}>{file.filename}</span>
        <span style={chatbotStyles.fileAttachmentSize}>
          {formatFileSize(file.size)}
        </span>
      </div>
    </div>
  );
};

/**
 * Messages is responsible for rendering the chat conversation thread,
 * including both user and bot messages. It also displays a loading message
 * when the bot is generating a response and automatically scrolls
 * to the newest message on update.
 */
export const Messages = ({
  messages,
  isLoading,
  loadingStatus,
  onSendPrompt,
}: MessagesProps) => {
  const [visibleDate, setVisibleDate] = useState("");
  const scrollTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(scrollTimer.current), []);
  const showDate = (thread: HTMLDivElement) => {
    // The thread is ordered vertically. Avoid measuring every earlier message on scroll.
    const rows = thread.children;
    const top = thread.getBoundingClientRect().top;
    let low = 0;
    let high = rows.length;
    while (low < high) {
      const mid = Math.floor((low + high) / 2);
      if (rows[mid].getBoundingClientRect().bottom <= top) low = mid + 1;
      else high = mid;
    }
    const row = rows.item(low) as HTMLElement | null;
    const date = new Date(row?.dataset.created ?? "");
    if (!Number.isFinite(date.getTime())) return;
    setVisibleDate(
      date.toLocaleDateString([], {
        day: "numeric",
        month: "long",
        year: "numeric",
      }),
    );
    window.clearTimeout(scrollTimer.current);
    scrollTimer.current = window.setTimeout(() => setVisibleDate(""), 1500);
  };
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const previousFirstId = useRef<string | undefined>(undefined);
  useEffect(() => {
    const firstId = messages[0]?.id;
    const openingHistory =
      messages.length > 1 && firstId !== previousFirstId.current;
    previousFirstId.current = firstId;
    messagesEndRef.current?.scrollIntoView({
      behavior: openingHistory ? "instant" : "smooth",
    });
  }, [messages, isLoading]);

  const renderMessage = (message: Message, index: number) => {
    const { sender, text, files } = message;
    const prompt = sender === "user" ? message : messages[index - 1];
    return (
      <MessageRow
        key={message.id}
        message={message}
        prompt={prompt}
        onSendPrompt={onSendPrompt}
      >
        <MessageBubble sender={sender} text={text} files={files} />
      </MessageRow>
    );
  };

  return (
    <div className="chatbot-thread-container">
      {visibleDate && <div className="chatbot-date-badge">{visibleDate}</div>}
      <div
        className="chatbot-thread"
        onScroll={(e) => showDate(e.currentTarget)}
      >
        {messages.length === 0 && !isLoading && (
          <p className="chatbot-empty-chat">
            Send a message or attach a build log.
          </p>
        )}
        {messages.map(renderMessage)}
        {isLoading && (
          <div className="chatbot-message-row" role="status">
            <span className="chatbot-typing-label">
              {loadingStatus || getChatbotText("generatingMessage")}
            </span>
            <div className="chatbot-message-bubble chatbot-message-loading">
              <LoadingDots />
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>
    </div>
  );
};

const MessageBubble = memo(function MessageBubble({
  sender,
  text,
  files,
}: Pick<Message, "sender" | "text" | "files">) {
  return (
    <div className="chatbot-message-bubble">
      {/* Render file attachments if present */}
      {files && files.length > 0 && (
        <div style={chatbotStyles.messageFilesContainer}>
          {files.map((file, index) => (
            <FileAttachmentDisplay
              key={`${file.filename}-${index}`}
              file={file}
            />
          ))}
        </div>
      )}
      {/* Render message content with code block support */}
      {parseMessageSegments(text).map((segment, segIdx) => {
        if (segment.type === "code") {
          return (
            <CodeBlock
              key={`code-${segIdx}`}
              language={segment.language || ""}
              code={segment.content}
            />
          );
        }

        // User messages are not Markdown and can contain a build log.
        // Keep an unfinished streamed fence intact until its closing line arrives.
        const content =
          sender === "user" || /`{3}|~{3}/.test(segment.content)
            ? segment.content
            : removeMarkdown(segment.content) || segment.content;
        return content
          .replace(/\r\n?/g, "\n")
          .replace(/^(?:[ \t]*\n)+|(?:\n[ \t]*)+$/g, "")
          .split(/\n(?:[ \t]*\n)+/)
          .filter((paragraph) => paragraph.trim())
          .map((paragraph, index) => (
            <p className="chatbot-message-text" key={`text-${segIdx}-${index}`}>
              {paragraph}
            </p>
          ));
      })}
    </div>
  );
});
