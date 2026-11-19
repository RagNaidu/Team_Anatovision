import { useCallback, useRef } from "react";

/**
 * Radix returns focus to a <Trigger> when a dialog closes. Our dialogs are opened by ordinary buttons (controlled `open`), so there is no trigger and focus
 * would fall back to <body>. This remembers what had focus when the dialog opened and puts focus back there when it closes (WCAG 2.4.3).
 */
export function useReturnFocus() {
  const opener = useRef<HTMLElement | null>(null);
  const onOpenAutoFocus = useCallback(() => {
    const a = document.activeElement;
    opener.current = a instanceof HTMLElement && a !== document.body ? a : null;
  }, []);
  const onCloseAutoFocus = useCallback((e: Event) => {
    const el = opener.current;
    opener.current = null;
    if (el && el.isConnected) { e.preventDefault(); el.focus(); }
  }, []);
  return { onOpenAutoFocus, onCloseAutoFocus };
}
