import { useEffect } from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "@/state/auth";
import { titleFor } from "@/lib/pageTitle";

/** Keeps document.title in step with the screen (and with the forced password screen). */
export function TitleSync() {
  const { pathname } = useLocation();
  const { mustChange } = useAuth();
  useEffect(() => { document.title = titleFor(pathname, mustChange); }, [pathname, mustChange]);
  return null;
}
