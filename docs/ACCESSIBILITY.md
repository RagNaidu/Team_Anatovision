# Accessibility status (target: WCAG 2.1 AA) - Step 6B

An honest status, not a certificate. Automated testing finds roughly a third of real accessibility problems; nothing here replaces a pass by a person with a screen reader.

## What was tested, and how
- **axe-core (via `@axe-core/playwright`, rules WCAG 2.0 A/AA and 2.1 A/AA)** on 18 screens/states, in Chrome at 1440 px: login; forced password change; Ask (empty, failed question, and a chat with each grade badge: checked, not supported, unverified, off; the Report-a-mistake dialog); first-use privacy notice; Privacy; Credits; Guide picker and a Guide station; Quiz setup and a Quiz question; instructor Overview, review queue, Notes list; roster import with a preview; Notes with the publish dialog open. Specs: `frontend/e2e-routes/axe.spec.ts` and `frontend/e2e/axe-mock.spec.ts`; every violation of every severity is written to `frontend/test-results/axe/` and a serious or critical one fails the test.
- **Keyboard and focus** (`frontend/e2e-routes/a11y.spec.ts`): skip link is the first tab stop and moves focus to `<main>`; thumbs up/down and Report a mistake work with Tab, Space and Enter; the report dialog and the publish dialog trap focus (12 Tab presses never leave), close with Escape and give focus back to the button that opened them; the import page's controls are reachable.
- **Live regions:** the Ask progress stage ("Checking against the course notes...") is in a polite `role=status` region; errors use `role=alert`; the "taking longer than usual" and "Lots of students are asking..." lines are `role=status`.
- **Other:** every screen has its own `<title>`; visible focus ring on every control (global `:focus-visible`, 2 px, offset); status is never by colour alone (each grade badge has an icon and words; thumbs use `aria-pressed`); `prefers-reduced-motion` switches the waiting dots and other animations off (tested); every form control has a label.

## Found and fixed in this step
| Finding | Severity | Fix |
|---|---|---|
| Loading placeholders had `aria-label` on a plain `div` (13 places) | serious (aria-prohibited-attr) | `role="status"` added |
| Overview: bank counts were links directly inside a `<dl>` | serious (definition-list, dlitem) | rebuilt as a grid of links |
| Guide step buttons, the enlarge-picture buttons and the lecture picker had an accessible name that did not contain their visible text | serious (label-content-name-mismatch) | names now come from the visible text (picture buttons: "Enlarge picture: ..." as hidden text) |
| Closing a dialog dropped focus to `<body>` (dialogs are opened by ordinary buttons, so Radix had no trigger to return to) | real keyboard problem (not an axe rule) | `useReturnFocus` in the Dialog and Sheet components |
| No skip link; pages without a main landmark (login, forced password screen); one static `<title>` | moderate | skip link, `<main id="main">` everywhere, per-screen titles |
| The Ask stage was not announced to screen readers | moderate | hidden polite status with the current stage |

## Remaining
- **Serious / critical axe violations: none** on the screens above.
- **Moderate / minor axe violations: none reported** on those screens.
- **Not covered by automation, so unverified:**
  - Colour contrast of the dark theme and of text on images (axe checks the light theme pages it loaded; dark mode and the guide-slide overlays were not scanned).
  - Screens not scanned: Quiz results and review, Question bank and editor, Student questions, Web quizzes, Access, the guide-image mark editor, the Guide chat messages, and every state that needs real data.
  - Zoom to 200% and 400% reflow, and text-spacing overrides: not tested (the layouts were checked at 1280, 768 and 390 px only).
  - The voice-input controls with real assistive technology.
  - Drag handles in the guide-mark editor are mouse-first (nudge buttons exist; the full editor was not tested by keyboard).
- **Needs a manual pass by a person with a screen reader (NVDA/JAWS on Windows, VoiceOver on macOS and iOS):** reading order and announcements of an Ask answer with citation markers and the source panel; the Guide station (steps, picture, marks); the quiz (radio group, timer-free flow, voice answers); the review queue; dialogs and the toast-like status messages; whether the link and button names make sense out of context.
