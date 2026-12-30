import { useEffect, useRef, useState } from "react";

export function useClipboard(text: string, duration = 2000) {
  const [copyStatus, setCopyStatus] = useState<"copied" | "failed" | null>(
    null,
  );
  const copyTimer = useRef<number | undefined>(undefined);
  const copyAttempt = useRef(0);

  useEffect(
    () => () => {
      copyAttempt.current += 1;
      window.clearTimeout(copyTimer.current);
    },
    [text],
  );

  const handleCopy = async () => {
    const attempt = ++copyAttempt.current;
    window.clearTimeout(copyTimer.current);
    setCopyStatus(null);

    try {
      await navigator.clipboard.writeText(text);
      if (attempt === copyAttempt.current) {
        setCopyStatus("copied");
        copyTimer.current = window.setTimeout(
          () => setCopyStatus(null),
          duration,
        );
      }
    } catch {
      if (attempt === copyAttempt.current) {
        setCopyStatus("failed");
      }
    }
  };

  return { copyStatus, handleCopy };
}
