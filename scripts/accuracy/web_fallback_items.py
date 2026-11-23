"""Three web-fallback questions for the Step 12 benchmark (added with the Nov 2026 decision to turn the web fallback ON for the class).

NOT part of the golden set (scripts/accuracy/hand_written.py) on purpose: the accuracy harness runs with the web OFF (sandbox.py) and its 'not_covered' items expect a
refusal, so adding web items there would change its counts and splits. Step 12 runs these separately with WEB_FALLBACK=on and WEB_ALLOW_WIKIPEDIA=on.

The terms were chosen because they are absent from the notes, the guides and OpenStax (best cosine under 0.68 or no usable passage) and have a Wikipedia page whose title
matches (checked live on 2026-11-22: 'Struthers' ligament', 'Lisfranc ligament', 'Zuckerkandl's tubercle (thyroid gland)'). 'What is the Krebs cycle?' and 'What does the term
anastomosis mean?' were NOT used: OpenStax answers both, so they never reach the web tier.
Expected for each: status answered, mode web, tier web, a Wikipedia source with a link, no course-notes or OpenStax citation, the web label in the student view, the grader
badge shown, and no sentence that the sources do not contain. Wikimedia sometimes answers 429 to bursts: a miss is "not found", never a made-up answer; re-run it once.
"""
WEB_FALLBACK_ITEMS = [
    {"id": "web-01", "question": "Where is the ligament of Struthers and what does it do?", "expected": "web_answer", "site": "Wikipedia", "page": "Struthers' ligament"},
    {"id": "web-02", "question": "What is the Lisfranc ligament and which bones does it connect?", "expected": "web_answer", "site": "Wikipedia", "page": "Lisfranc ligament"},
    {"id": "web-03", "question": "What is Zuckerkandl's tubercle?", "expected": "web_answer", "site": "Wikipedia", "page": "Zuckerkandl's tubercle (thyroid gland)"},
]
