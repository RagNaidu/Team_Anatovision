import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Meta } from "@/lib/meta";

/** GET /api/meta, read when the page opens (the publishing window's "open" flag changes with the clock, so it is not cached for long). */
export function useMeta(): Meta | null {
  const [meta, setMeta] = useState<Meta | null>(null);
  useEffect(() => { let live = true; void api.meta().then((m) => { if (live) setMeta(m); }); return () => { live = false; }; }, []);
  return meta;
}
