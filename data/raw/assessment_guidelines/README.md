# Assessment-writing references

## NBME manual

- File: `NBME Test Writing Guide.pdf`
- Title: *Constructing Written Test Questions for the Basic and Clinical Sciences*.
- Organization: National Board of Medical Examiners (NBME).
- Edition: fourth; preface dated December 2016.
- Length: 104 PDF pages.
- Added: 2026-10-20, from the PDF supplied by Ani.
- Original filename: `NBME Test Writing Guide.pdf`.
- SHA-256: `f5be7f6f42bbaac0306f212948412f33eb694428cdb5bc612ad5c81ebf1ec48b`.
- The project copy is byte-for-byte identical to the supplied file. Keep it unmodified.

The PDF's copyright/permission notice is on PDF page 2. It permits copying and distribution for noncommercial educational/scientific purposes with notices preserved and the document unmodified. Preserve that notice with the source file.

## Role in AnatoVision

Use this manual to guide **how assessment items are written and reviewed**. Keep it separate from the anatomy retrieval index: its clinical examples are not additional factual course material for Q&A or Guide.

Anatomical claims, correct answers, and explanations must still come from permitted course material and approved references. A question should cite its anatomical evidence; an item-writing review can separately cite the manual's relevant rule/page. The manual does not make a generated question NBME-approved or instructor-verified.

Suggested Quiz workflow, not yet implemented:

1. Choose the permitted lecture/guide and a small blueprint of learning objectives.
2. Retrieve evidence for each objective, applying existing access, withheld-content, and verified-fix rules.
3. Generate original one-best-answer items using the writing principles below; do not copy sample questions from the manual.
4. Review source support separately from item-writing quality. Reject unsupported keys, ambiguous alternatives, and unsupported rationales. Check that incorrect options are genuinely incorrect for the stem.
5. Present questions one at a time; reveal explanations and citations after submission.
6. Allow the professor to review/approve items before treating them as an assessment bank.

Use the existing BullsAI provider and `google/gemma-4-31B-it`; adding this reference does not require a provider change.

## Reading map and practical rules

PDF page numbers include the front matter; printed page numbers appear on the pages themselves.

| Topic | Printed pages | PDF pages | Application |
|---|---|---|---|
| One-best-answer format | 10 | 18 | A focused question, one best answer, and comparable options. |
| Technical item flaws | 11-19 | 19-27 | Check ambiguity, unnecessary complexity, grammatical/length clues, negative stems, and weak alternatives. |
| Core writing rules | 29-31 | 37-39 | Test an important objective, favor application, make the lead-in answerable before seeing options, use plausible parallel alternatives, and review the item. |
| Knowledge application and vignettes | 33 onward | 41 onward | Use a relevant scenario where the course evidence supports it; avoid padding a question with invented medical details. |
| Item analysis | 21-26 | 29-34 | Later, use actual student responses to inspect difficulty, discrimination, and distractor performance. Do not label model-estimated difficulty as measured performance. |

For the first anatomy Quiz, apply these principles to anatomy and lab learning objectives. Clinical diagnosis, treatment, or dosing examples in the manual do not expand the app's existing scope.

## Integration status

The original PDF and this reference note have been added only. No application code, prompts, anatomy indexes, accounts, or runtime student data were changed. Quiz remains unimplemented at the time of this addition.
