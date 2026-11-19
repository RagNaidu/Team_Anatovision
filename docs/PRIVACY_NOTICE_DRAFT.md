# Privacy notice: DRAFT - pending UBIT and Dr. Inglis approval

This is the text the app shows on the Privacy page and in the first-use notice (`frontend/src/lib/privacy.ts`). The numbers in braces are read from `GET /api/meta` at run time; they are never typed into the page. The UI itself does not say "draft".

**What is stored.** Your questions and the answers you get, your thumbs up or down, and any mistake report you send (with the comment you write). Your quiz attempts and Guide progress, and which lectures and guides you may open.

**Who can see it.** Your instructors can see your questions, the answers, your thumbs and your reports, so they can check the answers and improve the notes. Other students cannot.

**Where your questions go.** Your question, and the passages of the course notes needed to answer it, are sent to the university's AI service (BullsAI) to write the answer and to check it. (Only when the web fallback is on: a few keywords may be sent to Wikipedia.) Do not type personal or health information into the assistant: not your own, not anyone else's.

**How long it is kept.** Chat history is kept for {chat_retention_days} days after the last message in a chat, then deleted. The instructors' log of questions is kept for {question_log_retention_days} days. You can delete a chat yourself at any time.

**Voice input.** Off unless you turn it on. It only works when your browser can recognise speech on your own device. No audio is ever sent to AnatoVision. {voice_note}

**Questions about this.** Ask {VITE_PRIVACY_CONTACT, default "your course instructor"}.

The first-use notice shows the same facts in four lines, once per user per browser (remembered in `localStorage`, key `av_privacy_seen_<user id>`).
