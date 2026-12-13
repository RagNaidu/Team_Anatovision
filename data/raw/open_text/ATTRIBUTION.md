# Attribution: OpenStax Anatomy and Physiology 2e

| | |
|---|---|
| **Title** | Anatomy and Physiology 2e |
| **Publisher** | OpenStax, Rice University |
| **Senior contributing authors** | J. Gordon Betts, Peter Desaix, Eddie Johnson, Jody E. Johnson, Oksana Korol, Dean Kruse, Brandon Poe, James A. Wise, Mark Womble, Kelly A. Young (advisor: Robin J. Heyden). Full contributor list: Preface (module m46844). |
| **Licence** | **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)**, https://creativecommons.org/licenses/by-nc-sa/4.0/ |
| **Book page** | https://openstax.org/details/books/anatomy-and-physiology-2e |
| **Read online** | https://openstax.org/books/anatomy-and-physiology-2e/pages/1-introduction (access for free) |
| **Source files** | https://github.com/openstax/osbooks-anatomy-physiology, commit `5ae32b3f4bc24ed003e91dc38bf47dba80751044` (2026-09-08), directories `collections/` and `modules/` (CNXML), plus `LICENSE` and `README.md`. Images (`media/`) were not downloaded. |
| **Retrieved** | 2026-10-06 |

## Licence check (important)

The project brief (CLAUDE.md and the task) says this book is CC BY 4.0. It is not. Three OpenStax
sources agree it is **CC BY-NC-SA 4.0**:

- the book's collection metadata (`collections/anatomy-and-physiology-2e.collection.xml`, `md:license`),
- the repository `README.md` and `LICENSE`,
- OpenStax's CMS API for the book (`license_name`, `license_url`, `license_version`: 4.0).

Consequences to decide on before anything is shared or deployed:

- **NonCommercial**: the text (and anything derived from it that contains it) may not be used for commercial purposes.
- **ShareAlike**: adaptations (for example the records in `data/processed/openstax_sections.jsonl`, or answers that reproduce passages) must be shared under the same licence.
- **Attribution** is required wherever the text is shown (see below).

## Suggested credit line

> "Anatomy and Physiology 2e" by OpenStax (Betts, Desaix, Johnson, Johnson, Korol, Kruse, Poe, Wise, Womble, Young)
> is licensed under CC BY-NC-SA 4.0. Access for free at
> https://openstax.org/books/anatomy-and-physiology-2e/pages/1-introduction. Text was extracted from the
> original CNXML and reformatted as plain text; no content was rewritten.

## What was changed in `data/processed/openstax_sections.jsonl`

- Text extracted from CNXML into plain text, one record per section (see `src/ingest/openstax.py`).
- Whitespace normalised; superscripts and subscripts written as Unicode (Ca²⁺) or `^(x)` / `_(x)`.
- Cross-references that OpenStax renders as "Figure 14.12" have no number in the source and are shown as `[figure]`, `[table]` or `[reference]`.
- Left out: images and figure files (captions kept), the Preface, per-section "Interactive Link Questions", "Review Questions", "Critical Thinking Questions", reference lists, and "Link to Learning" boxes.

## Role in this project

Placeholder reference text (`source_type: open_text`, priority 3) until Dr. Inglis supplies an open-source lab text.
