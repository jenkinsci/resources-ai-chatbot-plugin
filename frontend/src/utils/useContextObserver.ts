import { useEffect, useState } from "react";
import type { BuildContext } from "../model/BuildContext";

const CONSOLE_FINISHED_EVENT = "jenkins:consoleFinished";

interface BuildStatusResponse {
  result: string | null;
  number?: number;
  fullDisplayName?: string;
}

const buildStatusUrl = (): string => {
  const buildPath = window.location.pathname.replace(/\/console\/?$/, "");
  return `${window.location.origin}${buildPath}/api/json?tree=result,number,fullDisplayName`;
};

/**
 * Shows the log-analysis toast for a failed Jenkins build console.
 */
export const useContextObserver = (isChatOpen: boolean) => {
  const [buildFailed, setBuildFailed] = useState(false);
  const [buildContext, setBuildContext] = useState<BuildContext | null>(null);
  const [showToast, setShowToast] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let failureFound = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const clearTimer = () => {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
    };

    const loadBuildStatus = async () => {
      setShowToast(false);

      if (!window.location.pathname.includes("/console")) {
        setBuildFailed(false);
        setBuildContext(null);
        return;
      }

      try {
        const response = await fetch(buildStatusUrl(), {
          credentials: "same-origin",
        });
        if (!response.ok) {
          return;
        }

        const status = (await response.json()) as BuildStatusResponse;
        const failed = status.result === "FAILURE";
        if (cancelled || failureFound) {
          return;
        }
        failureFound = failed;
        setBuildFailed(failed);
        setBuildContext({
          buildNumber: status.number ?? null,
          displayName: status.fullDisplayName ?? null,
        });
        if (!failed || isChatOpen) return;

        timer = setTimeout(() => {
          setShowToast(true);
          timer = null;
        }, 2000);
      } catch {
        setBuildFailed(false);
        setBuildContext(null);
        setShowToast(false);
      }
    };

    const handleConsoleFinished = () => {
      if (!failureFound) {
        loadBuildStatus();
      }
    };

    loadBuildStatus();
    window.addEventListener(CONSOLE_FINISHED_EVENT, handleConsoleFinished);

    return () => {
      cancelled = true;
      window.removeEventListener(CONSOLE_FINISHED_EVENT, handleConsoleFinished);
      clearTimer();
    };
  }, [isChatOpen]);

  return { buildFailed, buildContext, showToast, setShowToast };
};
