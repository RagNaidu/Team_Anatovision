/** "Skip to main content": the first stop for a keyboard user; visible only while it has focus. The target is <main id="main" tabIndex={-1}>. */
export function SkipLink() {
  return (
    <a href="#main" onClick={(e) => { const m = document.getElementById("main"); if (m) { e.preventDefault(); m.focus(); m.scrollIntoView?.(); } }}
      className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[100] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-[14px] focus:text-ink focus:shadow-float">
      Skip to main content
    </a>
  );
}
