import { useEffect, useState } from "react";

/** What the after-call summary can open. */
export interface SummaryActions {
  onFamily: () => void;
  onReport: () => void;
  onAgain: () => void;
}

/** Seconds since `since` (ms), ticking once a second; 0 when there is no start time. */
export function useElapsed(since: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (since === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [since]);
  return since === null ? 0 : Math.max(0, (now - since) / 1000);
}
