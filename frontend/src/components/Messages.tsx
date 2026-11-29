import React, { useEffect, useRef } from "react";
import {
  type Message,
  type Sender,
  type FileAttachment,
} from "../model/Message";
import { chatbotStyles } from "../styles/styles";
import { getChatbotText } from "../data/chatbotTexts";
import { LoadingDots } from "./LoadingDots";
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
  const fencePattern = /^[ \t]*(`{3,})[ \t]*([\w-]+)?[ \t]*$/;
  const inlinePattern = /(?<!`)(`{3,})([\w-]*)(.*?)(?<!`)\1(?!`)/g;
  let opening: {
    start: number;
    contentStart: number;
    length: number;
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
    if (opening) {
      if (fence && !fence[2] && fence[1].length >= opening.length) {
        appendBlock(
          opening.start,
          start + rawLine.length,
          opening.language,
          text.slice(opening.contentStart, start),
        );
        opening = null;
      }
    } else if (fence) {
      opening = {
        start,
        contentStart: start + rawLine.length,
        length: fence[1].length,
        language: fence[2] || "",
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
 * Props for the Messages component.
 */
export interface MessagesProps {
  messages: Message[];
  isLoading: boolean;
  loadingStatus: string | null;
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
}: MessagesProps) => {
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const renderMessage = (
    text: string,
    sender: Sender,
    key: React.Key,
    files?: FileAttachment[],
  ) => (
    <div key={key} className="chatbot-message-row" data-sender={sender}>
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

          return segment.content
            .replace(/\r\n?/g, "\n")
            .replace(/^(?:[ \t]*\n)+|(?:\n[ \t]*)+$/g, "")
            .split(/\n(?:[ \t]*\n)+/)
            .filter((paragraph) => paragraph.trim())
            .map((paragraph, index) => (
              <p
                className="chatbot-message-text"
                key={`text-${segIdx}-${index}`}
              >
                {paragraph}
              </p>
            ));
        })}
      </div>
    </div>
  );

  return (
    <div className="chatbot-thread">
      {messages.length === 0 && !isLoading && (
        <p className="chatbot-empty-chat">
          Send a message or attach a build log.
        </p>
      )}
      {messages.map((msg) =>
        renderMessage(msg.text, msg.sender, msg.id, msg.files),
      )}
      {isLoading && (
        <div className="chatbot-message-row">
          <div
            className="chatbot-message-bubble chatbot-message-loading"
            role="status"
          >
            <LoadingDots />
            {loadingStatus || getChatbotText("generatingMessage")}
          </div>
        </div>
      )}
      <div ref={messagesEndRef} />
    </div>
  );
};
