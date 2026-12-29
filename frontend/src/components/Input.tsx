import { useRef, type ReactNode } from "react";
import { getChatbotText } from "../data/chatbotTexts";
import { chatbotStyles } from "../styles/styles";
import {
  Paperclip,
  Image as ImageIcon,
  File,
  Square,
  Wrench,
  X,
} from "lucide-react";
import { AssistantIcon } from "./AssistantIcon";

/**
 * Props for the Input component.
 */
export interface InputProps {
  input: string;
  setInput: (value: string) => void;
  onSend: () => void;
  modelPicker?: ReactNode;
  /** Optional: files attached to the message */
  attachedFiles?: File[];
  /** Optional: callback when files are attached */
  onFilesAttached?: (files: File[]) => void;
  /** Optional: callback when a file is removed */
  onFileRemoved?: (index: number) => void;
  /** Optional: whether file upload is enabled */
  enableFileUpload?: boolean;
  /** Optional: file validation function */
  validateFile?: (file: File) => { isValid: boolean; error?: string };
  /** Optional: whether a message is currently being sent */
  isLoading?: boolean;
  isCreatingChat?: boolean;
  /** Optional: cancel the in-flight message */
  onCancel?: () => void;
  /** Optional: show the build-failure analysis action above the composer */
  showBuildFailureAction?: boolean;
  /** Optional: start analysis for the current Jenkins build */
  onAnalyzeBuild?: () => void;
}

/**
 * Input is a controlled textarea component for user message entry.
 * It supports multiline input and handles sending messages with Enter,
 * while allowing new lines with Shift+Enter. Enter does not send while a reply
 * is loading. Optionally supports file uploads.
 */
export const Input = ({
  input,
  setInput,
  onSend,
  modelPicker,
  attachedFiles = [],
  onFilesAttached,
  onFileRemoved,
  enableFileUpload = true,
  validateFile,
  isLoading = false,
  isCreatingChat = false,
  onCancel,
  showBuildFailureAction = false,
  onAnalyzeBuild,
}: InputProps) => {
  const pageName = document.title.replace(/\s+[-–—]\s+Jenkins$/, "");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const canSend =
    !isCreatingChat && !isLoading && (input.trim() || attachedFiles.length > 0);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (canSend) {
        onSend();
      }
    }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0 || !onFilesAttached) return;

    const validFiles: File[] = [];
    const errors: string[] = [];

    Array.from(files).forEach((file: File) => {
      const isDuplicate = attachedFiles.some(
        (existing) =>
          existing.name === file.name && existing.size === file.size,
      );

      if (isDuplicate) {
        errors.push(`${file.name}: File is already attached`);
        return;
      }
      if (validateFile) {
        const validation = validateFile(file);
        if (validation.isValid) {
          validFiles.push(file);
        } else {
          errors.push(`${file.name}: ${validation.error}`);
        }
      } else {
        validFiles.push(file);
      }
    });

    if (errors.length > 0) {
      alert(`Some files could not be added:\n${errors.join("\n")}`);
    }

    if (validFiles.length > 0) {
      onFilesAttached([...attachedFiles, ...validFiles]);
    }

    // Reset the input so the same file can be selected again
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleAttachClick = () => {
    fileInputRef.current?.click();
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  return (
    <div className="chatbot-composer-footer">
      {showBuildFailureAction && onAnalyzeBuild && (
        <div style={chatbotStyles.buildFailureActionBar}>
          <button
            type="button"
            style={chatbotStyles.analyzeBuildButton}
            onClick={onAnalyzeBuild}
            onFocus={(event) => {
              event.currentTarget.style.outline =
                "2px solid rgba(11, 102, 212, 0.3)";
              event.currentTarget.style.outlineOffset = "2px";
            }}
            onBlur={(event) => {
              event.currentTarget.style.outline = "none";
            }}
            onMouseEnter={(event) => {
              event.currentTarget.style.backgroundColor = "#e2edf9";
            }}
            onMouseDown={(event) => {
              event.currentTarget.style.transform = "translateY(1px)";
            }}
            onMouseUp={(event) => {
              event.currentTarget.style.transform = "translateY(0)";
            }}
            onMouseLeave={(event) => {
              event.currentTarget.style.backgroundColor = "#eef4fb";
              event.currentTarget.style.transform = "translateY(0)";
            }}
            title={getChatbotText("analyzeCurrentBuild")}
          >
            <Wrench size={15} strokeWidth={2} aria-hidden="true" />
            <span>{getChatbotText("analyzeCurrentBuild")}</span>
          </button>
        </div>
      )}
      <div className="chatbot-input">
        {attachedFiles.length > 0 && (
          <div className="chatbot-composer-files">
            {attachedFiles.map((file, index) => (
              <div
                key={`${file.name}-${index}`}
                className="chatbot-composer-file"
              >
                {file.type.startsWith("image/") ? (
                  <ImageIcon size={14} data-testid="file-icon-image" />
                ) : (
                  <File size={14} data-testid="file-icon-document" />
                )}
                <span className="chatbot-composer-filename" title={file.name}>
                  {file.name}
                </span>
                <small>{formatFileSize(file.size)}</small>
                {onFileRemoved && (
                  <button
                    type="button"
                    onClick={() => onFileRemoved(index)}
                    title="Remove file"
                    aria-label={`Remove ${file.name}`}
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
        {enableFileUpload && (
          <input
            ref={fileInputRef}
            type="file"
            multiple
            onChange={handleFileSelect}
            hidden
            accept=".txt,.log,.md,.json,.xml,.yaml,.yml,.py,.js,.ts,.tsx,.java,.groovy,.sh,.png,.jpg,.jpeg,.gif,.webp,.bmp"
            aria-label="Upload files"
          />
        )}

        <div className="chatbot-composer-actions">
          {pageName && (
            <span className="chatbot-page-name" title={pageName}>
              Page: <strong>{pageName}</strong>
            </span>
          )}
          {enableFileUpload && onFilesAttached && (
            <button
              type="button"
              onClick={handleAttachClick}
              className="chatbot-composer-attach"
              aria-label="Attach files"
              title="Attach files"
            >
              <Paperclip size={17} />
            </button>
          )}
          {modelPicker}
        </div>
        <div className="chatbot-composer-line">
          <textarea
            className="chatbot-composer-textarea"
            rows={1}
            value={input}
            placeholder={getChatbotText("placeholder")}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-label="Chat message"
          />
          {isLoading && onCancel ? (
            <button
              type="button"
              onClick={onCancel}
              className="chatbot-composer-submit"
              aria-label="Cancel"
              title="Cancel message"
            >
              <Square size={12} fill="currentColor" />
            </button>
          ) : (
            <button
              type="button"
              onClick={onSend}
              disabled={!canSend}
              className="chatbot-composer-submit"
              aria-label="Send"
              title="Send"
            >
              <AssistantIcon name="send" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
