import { useState } from "react";
import { Link } from "react-router-dom";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/state/auth";
import { useMeta } from "@/hooks/useMeta";
import { markNoticeSeen, noticePoints, shouldShowNotice } from "@/lib/privacy";

const storage = () => { try { return window.localStorage; } catch { return null; } };

/** The short first-use notice: once per user in this browser. Retention days come from /api/meta. */
export function PrivacyNotice() {
  const { user } = useAuth();
  const meta = useMeta();
  const [open, setOpen] = useState(() => shouldShowNotice(storage(), user?.id));
  if (!user) return null;
  function close() { markNoticeSeen(storage(), user!.id); setOpen(false); }
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent title="Before you start" description="A short note about your questions and your privacy.">
        <ul className="list-disc space-y-1.5 pl-5 text-[14px] text-body-2" data-testid="privacy-notice">
          {noticePoints(meta).map((p) => <li key={p}>{p}</li>)}
        </ul>
        <p className="mt-3 text-[13px] text-muted"><Link to="/privacy" onClick={close} className="underline underline-offset-2">Read the full privacy page</Link></p>
        <div className="mt-5 flex justify-end"><Button onClick={close}>I understand</Button></div>
      </DialogContent>
    </Dialog>
  );
}
