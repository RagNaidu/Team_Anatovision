import { useCallback, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { OVERRIDE_WARNING } from "@/lib/publishWindow";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { useMeta } from "@/hooks/useMeta";
import { windowLabel } from "@/lib/publishWindow";

/** The window sentence ("Publishing is allowed 18:00-07:00 ET.") for the Notes pages; nothing when no window is set. */
export function PublishWindowNote({ className }: { className?: string }) {
  const meta = useMeta();
  const text = windowLabel(meta?.publish_window);
  return text ? <p className={className ?? "text-[13px] text-muted"} data-testid="publish-window">{text}</p> : null;
}

/**
 * Publish, Edit, Rollback, Archive and Restore all rebuild the search index. Outside the window the server answers 409 publish_window; `run` then asks
 * "Publish anyway?" and, only after the confirmation, repeats the call with override=true. Cancelling throws the server's own message, so the caller shows it.
 *   const { run, dialog } = useWindowGuard();   ... await run((override) => api.notesArchive(id, override));   ... {dialog}
 */
export function useWindowGuard() {
  const [ask, setAsk] = useState<{ message: string } | null>(null);
  const resolver = useRef<((go: boolean) => void) | null>(null);

  const run = useCallback(async <T,>(call: (override: boolean) => Promise<T>): Promise<T> => {
    try {
      return await call(false);
    } catch (e) {
      if (!(e instanceof ApiError) || e.kind !== "publish_window") throw e;
      const go = await new Promise<boolean>((resolve) => { resolver.current = resolve; setAsk({ message: e.message }); });
      if (!go) throw e;
      return call(true);
    }
  }, []);

  function answer(go: boolean) { const r = resolver.current; resolver.current = null; setAsk(null); r?.(go); }
  const dialog = (
    <Dialog open={ask !== null} onOpenChange={(o) => { if (!o) answer(false); }}>
      <DialogContent title="Outside the publishing window" description={ask?.message}>
        <p role="alert" className="text-[14px] text-body-2" data-testid="override-warning">{OVERRIDE_WARNING}</p>
        <div className="mt-5 flex justify-end gap-2">
          <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
          <Button variant="danger" onClick={() => answer(true)}>Publish anyway</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
  return { run, dialog };
}
