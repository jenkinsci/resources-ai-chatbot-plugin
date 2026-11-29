import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download, PlayCircle } from "lucide-react";
import {
  validatePipeline,
  type PipelineValidationResponse,
} from "../api/chatbot";
import { chatbotStyles } from "../styles/styles";

interface CodeBlockProps {
  language: string;
  code: string;
}

type ValidationState =
  | { status: "checking" | "unavailable" }
  | { status: "done"; report: PipelineValidationResponse };

export const CodeBlock = ({ language, code }: CodeBlockProps) => (
  <CodeBlockContent
    key={JSON.stringify([language, code])}
    language={language}
    code={code}
  />
);

const CodeBlockContent = ({ language, code }: CodeBlockProps) => {
  const [copyStatus, setCopyStatus] = useState<"copied" | "failed" | null>(
    null,
  );
  const [downloadFailed, setDownloadFailed] = useState(false);
  const [validation, setValidation] = useState<ValidationState | null>(null);
  const copyTimer = useRef<number | undefined>(undefined);
  const copyAttempt = useRef(0);
  const validationRequest = useRef<AbortController | null>(null);

  const isJenkinsPipeline =
    /^(jenkinsfile|groovy)$/i.test(language) ||
    /^[\t ]*(?:pipeline\s*\{|node\s*[({])/m.test(code);
  const validating = validation?.status === "checking";
  const blockLabel = isJenkinsPipeline ? "Jenkinsfile" : language || "Code";

  useEffect(() => {
    return () => {
      copyAttempt.current += 1;
      window.clearTimeout(copyTimer.current);
      validationRequest.current?.abort();
    };
  }, []);

  const handleCopy = async () => {
    const attempt = ++copyAttempt.current;
    window.clearTimeout(copyTimer.current);
    setCopyStatus(null);

    try {
      await navigator.clipboard.writeText(code);
      if (attempt === copyAttempt.current) {
        setCopyStatus("copied");
        copyTimer.current = window.setTimeout(() => setCopyStatus(null), 2000);
      }
    } catch {
      if (attempt === copyAttempt.current) {
        setCopyStatus("failed");
      }
    }
  };

  const handleDownload = () => {
    const link = document.createElement("a");
    let objectUrl: string | undefined;
    setDownloadFailed(false);
    try {
      // Keep Chromium from adding .txt to the extensionless filename.
      objectUrl = URL.createObjectURL(
        new Blob([code], { type: "application/octet-stream" }),
      );
      link.href = objectUrl;
      link.download = "Jenkinsfile";
      link.hidden = true;
      document.body.appendChild(link);
      link.click();
    } catch {
      setDownloadFailed(true);
    } finally {
      link.remove();
      if (objectUrl) {
        const url = objectUrl;
        // Give the browser time to consume the URL after the click.
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    }
  };

  const handleValidate = async () => {
    if (validationRequest.current) {
      return;
    }
    const controller = new AbortController();
    validationRequest.current = controller;
    setValidation({ status: "checking" });

    try {
      const report = await validatePipeline(code, controller.signal);
      if (!controller.signal.aborted) {
        setValidation(
          report ? { status: "done", report } : { status: "unavailable" },
        );
      }
    } catch {
      if (!controller.signal.aborted) {
        setValidation({ status: "unavailable" });
      }
    } finally {
      validationRequest.current = null;
    }
  };

  return (
    <div className="chatbot-code-block" data-testid="code-block">
      <div className="chatbot-code-toolbar">
        <span className="chatbot-code-language" title={blockLabel}>
          {blockLabel}
        </span>
        <div className="chatbot-code-actions">
          {isJenkinsPipeline && (
            <>
              <button
                type="button"
                onClick={handleValidate}
                disabled={validating || !code.trim()}
                aria-label="Check Pipeline Structure"
                title="Check pipeline structure"
              >
                <PlayCircle size={13} aria-hidden="true" />
                <span>{validating ? "Checking…" : "Check"}</span>
              </button>
              <button
                type="button"
                onClick={handleDownload}
                className="chatbot-code-download"
                aria-label="Download Jenkinsfile"
                title="Download Jenkinsfile"
              >
                <Download size={15} aria-hidden="true" />
              </button>
            </>
          )}
          <button
            type="button"
            onClick={handleCopy}
            data-copied={copyStatus === "copied" || undefined}
            aria-label="Copy Code"
            title="Copy code"
          >
            {copyStatus === "copied" ? (
              <>
                <Check size={15} aria-hidden="true" />
                <span>Copied!</span>
              </>
            ) : (
              <>
                <Copy size={15} aria-hidden="true" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>
      </div>

      <pre
        className="chatbot-code-content"
        style={chatbotStyles.codeBlockContent}
        tabIndex={0}
        aria-label="Code sample"
      >
        <code>{code}</code>
      </pre>

      <div role="status">
        {copyStatus === "copied" && (
          <span className="chatbot-sr-only">Code copied.</span>
        )}
        {copyStatus === "failed" && (
          <div style={chatbotStyles.validationBanner(false)}>
            Could not copy code. You can select and copy it manually.
          </div>
        )}
        {downloadFailed && (
          <div style={chatbotStyles.validationBanner(false)}>
            Could not download the Jenkinsfile.
          </div>
        )}
      </div>
      <div role="status">
        {validation?.status === "unavailable" && (
          <div style={chatbotStyles.validationBanner(false)}>
            Validation service unavailable. Try again.
          </div>
        )}
        {validation?.status === "done" && (
          <ValidationReport report={validation.report} />
        )}
      </div>
    </div>
  );
};

const ValidationReport = ({
  report,
}: {
  report: PipelineValidationResponse;
}) => (
  <div
    style={chatbotStyles.validationBanner(report.is_valid)}
    data-testid="validation-result"
  >
    <div>
      <strong>
        {report.is_valid
          ? "No structural issues found"
          : "Pipeline structural issues found"}
      </strong>
    </div>
    <div>
      This check covers common Jenkinsfile structures. Jenkins compatibility and
      runtime behavior are outside its scope.
    </div>
    {report.stages.length > 0 && <div>Stages: {report.stages.join(" ➔ ")}</div>}
    {report.errors.map((error, index) => (
      <div key={index}>Error: {error}</div>
    ))}
    {report.warnings.map((warning, index) => (
      <div key={index}>Warning: {warning}</div>
    ))}
    {report.suggestions.map((suggestion, index) => (
      <div key={index}>Suggestion: {suggestion}</div>
    ))}
  </div>
);
