# Revised notes and guides: match report (2026-11-02)

Matching is by CONTENT, never by title or lecture number (the revised set renumbers, renames and merges lectures). Method: every section of every v1 lecture is compared with every section of every revised lecture (tf-idf cosine). A v1 section is **unchanged** at >= 0.98, **edited** from 0.50, **rewritten** from 0.30 (same topic, new wording), **removed** below that. A file's content "went to" the revised file that holds most of its carried sections. Nothing in the index, the flags or the fixes has been changed.

Revised files unzipped (read only): **28 lecture notes** into `data/raw/notes_revised/`, **26 dissection guides** into `data/raw/dissection_guides_revised/` (`__MACOSX`, `~$` and `.DS_Store` skipped). Current files (v1): 26 notes, 27 guides. The v1 files stay where they are and become version 1.

## Lecture notes: every v1 file and where its content went

| v1 file (current) | best v2 file | sections | unchanged | edited | rewritten | removed | relation | flag |
|---|---|---|---|---|---|---|---|---|
| ANA407 Class 28 - The Posterior Abdominal Wall.docx | Lecture 20 - The Digestive System - Notes.docx | 18 | 8 | 10 | 0 | 0 | same document |  |
| Lecture 01 - The Vertebral Column - Notes.docx | Lecture 01 - The Vertebral Column - Notes - Reviewed.docx | 21 | 19 | 2 | 0 | 0 | same document |  |
| Lecture 02 - Muscles of the Back - Notes.docx | Lecture 02 - Muscles of the Back - Notes.docx | 12 | 12 | 0 | 0 | 0 | same document |  |
| Lecture 03 - Nerves Spinal Cord and Meninges - Notes.docx | Lecture 03 - Nerves, Spinal Cord and Meninges - Notes.docx | 10 | 10 | 0 | 0 | 0 | same document |  |
| Lecture 04 - The Shoulder - Notes.docx | Lecture 04 - The_Shoulder - Notes.docx | 23 | 21 | 2 | 0 | 0 | same document |  |
| Lecture 05 - The Axilla - Notes.docx | Lecture 05 - The Axilla - Notes.docx | 15 | 15 | 0 | 0 | 0 | same document |  |
| Lecture 06 - The Brachium - Notes.docx | Lecture 06 - The Brachium - Notes.docx | 23 | 23 | 0 | 0 | 0 | same document |  |
| Lecture 07 - The Antebrachium - Notes.docx | Lecture 07 - The Antebrachium - Notes.docx | 52 | 48 | 4 | 0 | 0 | same document |  |
| Lecture 08 - Anterior and Medial Thigh - Notes.docx | Lecture 08 - Anterior and Medial Thigh - Notes.docx | 36 | 32 | 4 | 0 | 0 | same document |  |
| Lecture 09 - The Hand - Notes.docx | Lecture 09 - The Hand - Notes.docx | 35 | 31 | 4 | 0 | 0 | same document |  |
| Lecture 10 - Anterior and Lateral Leg - Notes.docx | Lecture 10 - Anterior and Lateral Leg - Notes.docx | 14 | 13 | 1 | 0 | 0 | same document |  |
| Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | 19 | 13 | 6 | 0 | 0 | same document |  |
| Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | 45 | 39 | 6 | 0 | 0 | same document |  |
| Lecture 13 - The Hip and Knee Joints - Notes.docx | Lecture 13 - The Hip and Knee Joints - Notes.docx | 15 | 14 | 1 | 0 | 0 | same document |  |
| Lecture 14 - Anterior Triangle of the Neck - Notes.doc | Lecture 22 - Anterior Triangle of the Neck - Notes.docx | 13 | 0 | 0 | 8 | 5 | same document | CHECK |
| Lecture 14 - The Pelvic Cavity - Notes.docx | Lecture 14 - The Pelvic Cavity - Notes.docx | 32 | 27 | 5 | 0 | 0 | same document |  |
| Lecture 15 - Face and Parotid Region - Notes.doc | Lecture 23 - Skull, Scalp, and Face - Notes.docx | 22 | 0 | 0 | 8 | 14 | same document | CHECK |
| Lecture 15 - The Perineum - Notes.docx | Lecture 15 - The Perineum - Notes.docx | 13 | 13 | 0 | 0 | 0 | same document |  |
| Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | 55 | 0 | 2 | 20 | 33 | same document | CHECK |
| Lecture 16 - Posterior Thigh and Popliteal Fossa - Student Notes.docx | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | 15 | 14 | 1 | 0 | 0 | merged: Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx also holds Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | CHECK |
| Lecture 16 - Temporal, Masseteric, and Infratemporal Region - Notes.doc | Lecture 26 - The Infratemporal Fossa - Notes.docx | 10 | 0 | 2 | 5 | 3 | same document |  |
| Lecture 16b - Middle Ear - Notes.doc | Lecture 25 - Middle Ear - Notes.docx | 12 | 7 | 5 | 0 | 0 | same document |  |
| Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges - Notes.doc | - | 13 | 0 | 0 | 0 | 13 | gone: v1 content is not in the revision | CHECK |
| Lecture 20 - Larynx - Notes.doc | ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | 17 | 0 | 4 | 9 | 4 | same document |  |
| Lecture 21 - Nasal Cavity - Notes.doc | ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | 9 | 0 | 0 | 8 | 1 | merged: ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx also holds Lecture 20 - Larynx - Notes.doc | CHECK |
| Lecture 22 - Oral Cavity - Notes.doc | ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | 13 | 0 | 3 | 7 | 3 | merged: ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx also holds Lecture 20 - Larynx - Notes.doc | CHECK |

## Lecture notes: every v2 file and where its content came from

| v2 file (revised) | best v1 file | sections | unchanged | edited | rewritten | NEW (no v1 text) | relation | flag |
|---|---|---|---|---|---|---|---|---|
| ANA407 Class 33 - The Orbit - Notes.docx | Lecture 21 - Nasal Cavity - Notes.doc | 19 | 0 | 0 | 2 | 17 (89%) | no v1 counterpart | NEW FILE |
| ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | Lecture 20 - Larynx - Notes.doc | 51 | 0 | 7 | 23 | 21 (41%) | same document |  |
| Lecture 01 - The Vertebral Column - Notes - Reviewed.docx | Lecture 01 - The Vertebral Column - Notes.docx | 21 | 19 | 2 | 0 | 0 (0%) | same document |  |
| Lecture 02 - Muscles of the Back - Notes.docx | Lecture 02 - Muscles of the Back - Notes.docx | 12 | 12 | 0 | 0 | 0 (0%) | same document |  |
| Lecture 03 - Nerves, Spinal Cord and Meninges - Notes.docx | Lecture 03 - Nerves Spinal Cord and Meninges - Notes.docx | 10 | 10 | 0 | 0 | 0 (0%) | same document |  |
| Lecture 04 - The_Shoulder - Notes.docx | Lecture 04 - The Shoulder - Notes.docx | 23 | 21 | 2 | 0 | 0 (0%) | same document |  |
| Lecture 05 - The Axilla - Notes.docx | Lecture 05 - The Axilla - Notes.docx | 15 | 15 | 0 | 0 | 0 (0%) | same document |  |
| Lecture 06 - The Brachium - Notes.docx | Lecture 06 - The Brachium - Notes.docx | 23 | 23 | 0 | 0 | 0 (0%) | same document |  |
| Lecture 07 - The Antebrachium - Notes.docx | Lecture 07 - The Antebrachium - Notes.docx | 52 | 48 | 4 | 0 | 0 (0%) | same document |  |
| Lecture 08 - Anterior and Medial Thigh - Notes.docx | Lecture 08 - Anterior and Medial Thigh - Notes.docx | 36 | 32 | 4 | 0 | 0 (0%) | same document |  |
| Lecture 09 - The Hand - Notes.docx | Lecture 09 - The Hand - Notes.docx | 35 | 31 | 4 | 0 | 0 (0%) | same document |  |
| Lecture 10 - Anterior and Lateral Leg - Notes.docx | Lecture 10 - Anterior and Lateral Leg - Notes.docx | 14 | 13 | 1 | 0 | 0 (0%) | same document |  |
| Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | 27 | 21 | 6 | 0 | 0 (0%) | same document |  |
| Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | 45 | 39 | 6 | 0 | 0 (0%) | same document |  |
| Lecture 13 - The Hip and Knee Joints - Notes.docx | Lecture 13 - The Hip and Knee Joints - Notes.docx | 15 | 14 | 1 | 0 | 0 (0%) | same document |  |
| Lecture 14 - The Pelvic Cavity - Notes.docx | Lecture 14 - The Pelvic Cavity - Notes.docx | 32 | 27 | 5 | 0 | 0 (0%) | same document |  |
| Lecture 15 - The Perineum - Notes.docx | Lecture 15 - The Perineum - Notes.docx | 13 | 13 | 0 | 0 | 0 (0%) | same document |  |
| Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | 24 | 0 | 3 | 13 | 8 (33%) | same document |  |
| Lecture 17 - Anterolateral Thoracoabdominal Wall script.docx | Lecture 08 - Anterior and Medial Thigh - Notes.docx | 8 | 0 | 0 | 1 | 7 (88%) | no v1 counterpart | NEW FILE |
| Lecture 18 - Pleural Cavity and Lungs - Notes.docx | Lecture 08 - Anterior and Medial Thigh - Notes.docx | 8 | 0 | 0 | 1 | 7 (88%) | no v1 counterpart | NEW FILE |
| Lecture 19 - The Heart - Notes.docx | - | 12 | 0 | 0 | 0 | 12 (100%) | no v1 counterpart | NEW FILE |
| Lecture 20 - The Digestive System - Notes.docx | ANA407 Class 28 - The Posterior Abdominal Wall.docx | 22 | 8 | 10 | 1 | 3 (14%) | same document |  |
| Lecture 21 - The Posterior Abdominal Wall - Notes.docx | Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | 8 | 0 | 0 | 1 | 7 (88%) | no v1 counterpart | NEW FILE |
| Lecture 22 - Anterior Triangle of the Neck - Notes.docx | Lecture 14 - Anterior Triangle of the Neck - Notes.doc | 5 | 0 | 0 | 4 | 1 (20%) | same document |  |
| Lecture 23 - Skull, Scalp, and Face - Notes.docx | Lecture 15 - Face and Parotid Region - Notes.doc | 25 | 0 | 0 | 7 | 18 (72%) | same document |  |
| Lecture 24 - Cranial Nerves - Notes.docx | Lecture 15 - Face and Parotid Region - Notes.doc | 17 | 0 | 0 | 6 | 11 (65%) | v1 file Lecture 15 - Face and Parotid Region - Notes.doc went mostly to Lecture 23 - Skull, Scalp, and Face - Notes.docx | CHECK |
| Lecture 25 - Middle Ear - Notes.docx | Lecture 16b - Middle Ear - Notes.doc | 19 | 7 | 9 | 3 | 0 (0%) | same document |  |
| Lecture 26 - The Infratemporal Fossa - Notes.docx | Lecture 16 - Temporal, Masseteric, and Infratemporal Region - Notes.doc | 14 | 0 | 1 | 10 | 3 (21%) | same document |  |

### Revised files that took content from more than one v1 file

- **ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx** <- Lecture 20 - Larynx - Notes.doc; Lecture 21 - Nasal Cavity - Notes.doc; Lecture 22 - Oral Cavity - Notes.doc
- **Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx** <- Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx; Lecture 16 - Posterior Thigh and Popliteal Fossa - Student Notes.docx

### v1 files whose content was split across several revised files

- none

### New in the revision (no v1 counterpart)

- **ANA407 Class 33 - The Orbit - Notes.docx**: only 11% of it is carried from any v1 file (closest: Lecture 21 - Nasal Cavity - Notes.doc)
- **Lecture 17 - Anterolateral Thoracoabdominal Wall script.docx**: only 12% of it is carried from any v1 file (closest: Lecture 08 - Anterior and Medial Thigh - Notes.docx)
- **Lecture 18 - Pleural Cavity and Lungs - Notes.docx**: only 12% of it is carried from any v1 file (closest: Lecture 08 - Anterior and Medial Thigh - Notes.docx)
- **Lecture 19 - The Heart - Notes.docx**: only 0% of it is carried from any v1 file (closest: -)
- **Lecture 21 - The Posterior Abdominal Wall - Notes.docx**: only 12% of it is carried from any v1 file (closest: Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx)

### v1 files whose content is not in the revision (missing)

- **Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges - Notes.doc**

### Matches to check

- Lecture 14 - Anterior Triangle of the Neck - Notes.doc -> Lecture 22 - Anterior Triangle of the Neck - Notes.docx: same document; 46% of its sections found in that file
- Lecture 15 - Face and Parotid Region - Notes.doc -> Lecture 23 - Skull, Scalp, and Face - Notes.docx: same document; 18% of its sections found in that file
- Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx -> Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx: same document; 38% of its sections found in that file
- Lecture 16 - Posterior Thigh and Popliteal Fossa - Student Notes.docx -> Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx: merged (Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx also holds Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx); 100% of its sections found in that file
- Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges - Notes.doc -> -: gone (v1 content is not in the revision); 0% of its sections found in that file
- Lecture 21 - Nasal Cavity - Notes.doc -> ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx: merged (ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx also holds Lecture 20 - Larynx - Notes.doc); 67% of its sections found in that file
- Lecture 22 - Oral Cavity - Notes.doc -> ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx: merged (ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx also holds Lecture 20 - Larynx - Notes.doc); 62% of its sections found in that file

### Matched by content although the TITLE differs

- ANA407 Class 28 - The Posterior Abdominal Wall  ->  Lecture 20 - The Digestive System
- Lecture 03 - Nerves Spinal Cord and Meninges  ->  Lecture 03 - Nerves, Spinal Cord and Meninges
- Lecture 04 - The Shoulder  ->  Lecture 04 - The_Shoulder
- Lecture 15 - Face and Parotid Region  ->  Lecture 23 - Skull, Scalp, and Face
- Lecture 16 - Posterior Thigh and Popliteal Fossa  ->  Lecture 11 - Gluteal Region and Posterior Thigh
- Lecture 16 - Temporal, Masseteric, and Infratemporal Region  ->  Lecture 26 - The Infratemporal Fossa
- Lecture 20 - Larynx  ->  ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx
- Lecture 21 - Nasal Cavity  ->  ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx
- Lecture 22 - Oral Cavity  ->  ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx

## Dissection guides

Matched: 26 of 26 revised guides (tf-idf cosine of the slide text, one-to-one).

| v1 file (current) | v2 file (revised) | score | runner-up | note |
|---|---|---|---|---|
| Class 02 Dissection Guide - The Superficial Back.pptx | Class 02 - Superficial Back.pptx | 0.99 | 0.25 |  |
| Class 03 Dissection Guide - The Back Muscles.pptx | Class 03 – Muscles of the Back.pptx | 1.00 | 0.25 |  |
| Class 04 Dissection Guide - Laminectomy and Suboccipital Region.pptx | Class 04 – Laminectomy.pptx | 1.00 | 0.20 |  |
| Class 05 Dissection Guide - Scapular and Deltoid Regions.pptx | Class 05 - Scapular and Deltoid Regions.pptx | 0.99 | 0.30 |  |
| Class 06 Dissection Guide - Pectoral Region and Axilla.pptx | Class 06 - Axilla and Brachial Plexus.pptx | 0.99 | 0.29 |  |
| Class 07 Dissection Guide - Anterior Arm and Forearm.pptx | Class 07 - Anterior Arm and Forearm.pptx | 0.99 | 0.42 |  |
| Class 08 Dissection Guide - Posterior Arm and Forearm.pptx | Class 08 - Posterior Arm and Forearm.pptx | 1.00 | 0.42 |  |
| Class 10 Dissection Guide - The Hand.pptx | Class 10 - The Hand.pptx | 0.97 | 0.28 |  |
| Class 14 Dissection Guide - Gluteal Region.pptx | Class 14 - The Gluteal Region.pptx | 1.00 | 0.19 |  |
| Class 15 Dissection Guide - The Anteromedial Thigh.pptx | Class 15 - The Anteromedial Thigh.pptx | 1.00 | 0.32 |  |
| Class 16 Dissection Guide - Posterior Thigh and Popliteal Fossa.pptx | Class 16 - Posterior Thigh and Popliteal Fossa.pptx | 0.98 | 0.32 |  |
| Class 17 Dissection Guide - The Hip and Knee Joints.pptx | Class 17 - The Hip and Knee.pptx | 1.00 | 0.25 |  |
| Class 18 Dissection Guide - The Posterior Leg.pptx | Class 18 - The Posterior Leg.pptx | 0.99 | 0.39 |  |
| Class 19 Dissection Guide - The Anterolateral Leg and Ankle.pptx | Class 19 - The Anterolateral Leg and Ankle.pptx | 0.97 | 0.39 |  |
| Class 20 Dissection Guide - The Foot.pptx | Class 20 - The Foot.pptx | 0.98 | 0.31 |  |
| Class 24 Dissection Guide - The Anterolateral Thoracoabdominal Wall.pptx | Class 24 - The Anterolateral Thoracoabdominal Wall.pptx | 1.00 | 0.22 |  |
| Class 25 Dissection Guide - The Pleural Cavities and Lungs.pptx | Class 25 - The Pleural Cavities and Lungs.pptx | 1.00 | 0.24 |  |
| Class 26 Dissection Guide - The Mediastinum and Heart.pptx | Class 26 - The Mediastinum and Heart.pptx | 1.00 | 0.24 |  |
| Class 27 Dissection Guide - The Digestive Tract.pptx | Class 27 - The Digestive Tract.pptx | 1.00 | 0.34 |  |
| Class 28 Dissection Guide - The Posterior Abdominal Wall.pptx | Class 28 - The Posterior Abdominal Wall.pptx | 1.00 | 0.34 |  |
| Class 29 Dissection Guide - The Triangles of the Neck.pptx | Class 29 - The Triangles of the Neck.pptx | 0.99 | 0.26 |  |
| Class 30 Dissection Guide - The Skull, Scalp, and Face.pptx | Class 30 - The Skull, Scalp, and Face.pptx | 1.00 | 0.33 |  |
| Class 31 Dissection Guide - Craniectomy and Brain Removal.pptx | Class 31 - Craniectomy and Brain.pptx | 0.99 | 0.24 |  |
| Class 32 Dissection Guide - Temporal and Infratemporal Regions.pptx | Class 32 - Temporal and Infratemporal Regions.pptx | 1.00 | 0.33 |  |
| Class 33 Dissection Guide - The Orbit.pptx | Class 33 - The Orbit.pptx | 1.00 | 0.20 |  |
| Class 33 Dissection Guide - The Oronasal Cavities.pptx | Class 34 - The Oronasal Cavities.pptx | 0.99 | 0.98 | LOW CONFIDENCE (two v1 guides are almost the same text) |

### New guides (no v1 counterpart)

- none

### v1 guides with no v2 counterpart

- **Class 34 Dissection Guide - The Pharynx and Oronasal Cavities.pptx**: closest v2 guide is *Class 34 - The Oronasal Cavities.pptx* at 0.98: merged into it

## Does the guide -> lecture map (`data/dissection_guides_map.json`) still hold?

For every revised guide: the revised lecture it matches best by content (tf-idf) against what the v1 map said for the v1 guide it replaces, carried over to the revised lecture that v1 lecture went to. A disagreement is a proposal, not a change; the real map is rebuilt later (embeddings + the judge).

| revised guide | v1 guide it replaces | v1 map said | that lecture is now | best revised lecture by content | score | agrees |
|---|---|---|---|---|---|---|
| Class 02 - Superficial Back.pptx | Class 02 Dissection Guide - The Superficial Back.pptx | Lecture 02 - Muscles of the Back | Lecture 02 - Muscles of the Back - Notes.docx | Lecture 02 - Muscles of the Back - Notes.docx | 0.13 | yes |
| Class 03 – Muscles of the Back.pptx | Class 03 Dissection Guide - The Back Muscles.pptx | Lecture 02 - Muscles of the Back | Lecture 02 - Muscles of the Back - Notes.docx | Lecture 02 - Muscles of the Back - Notes.docx | 0.39 | yes |
| Class 04 – Laminectomy.pptx | Class 04 Dissection Guide - Laminectomy and Suboccipital Region.pptx | Lecture 03 - Nerves Spinal Cord and Meninges | Lecture 03 - Nerves, Spinal Cord and Meninges - Notes.docx | Lecture 03 - Nerves, Spinal Cord and Meninges - Notes.docx | 0.22 | yes |
| Class 05 - Scapular and Deltoid Regions.pptx | Class 05 Dissection Guide - Scapular and Deltoid Regions.pptx | Lecture 04 - The Shoulder | Lecture 04 - The_Shoulder - Notes.docx | Lecture 04 - The_Shoulder - Notes.docx | 0.31 | yes |
| Class 06 - Axilla and Brachial Plexus.pptx | Class 06 Dissection Guide - Pectoral Region and Axilla.pptx | Lecture 05 - The Axilla | Lecture 05 - The Axilla - Notes.docx | Lecture 05 - The Axilla - Notes.docx | 0.37 | yes |
| Class 07 - Anterior Arm and Forearm.pptx | Class 07 Dissection Guide - Anterior Arm and Forearm.pptx | Lecture 06 - The Brachium | Lecture 06 - The Brachium - Notes.docx | Lecture 06 - The Brachium - Notes.docx | 0.40 | yes |
| Class 08 - Posterior Arm and Forearm.pptx | Class 08 Dissection Guide - Posterior Arm and Forearm.pptx | Lecture 07 - The Antebrachium | Lecture 07 - The Antebrachium - Notes.docx | Lecture 07 - The Antebrachium - Notes.docx | 0.40 | yes |
| Class 10 - The Hand.pptx | Class 10 Dissection Guide - The Hand.pptx | Lecture 09 - The Hand | Lecture 09 - The Hand - Notes.docx | Lecture 09 - The Hand - Notes.docx | 0.43 | yes |
| Class 14 - The Gluteal Region.pptx | Class 14 Dissection Guide - Gluteal Region.pptx | Lecture 11 - Gluteal Region and Posterior Thigh | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | 0.29 | yes |
| Class 15 - The Anteromedial Thigh.pptx | Class 15 Dissection Guide - The Anteromedial Thigh.pptx | Lecture 08 - Anterior and Medial Thigh | Lecture 08 - Anterior and Medial Thigh - Notes.docx | Lecture 08 - Anterior and Medial Thigh - Notes.docx | 0.39 | yes |
| Class 16 - Posterior Thigh and Popliteal Fossa.pptx | Class 16 Dissection Guide - Posterior Thigh and Popliteal Fossa.pptx | Lecture 16 - Posterior Thigh and Popliteal Fossa | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | Lecture 11 - Gluteal Region and Posterior Thigh - Notes.docx | 0.36 | yes |
| Class 17 - The Hip and Knee.pptx | Class 17 Dissection Guide - The Hip and Knee Joints.pptx | Lecture 13 - The Hip and Knee Joints | Lecture 13 - The Hip and Knee Joints - Notes.docx | Lecture 13 - The Hip and Knee Joints - Notes.docx | 0.34 | yes |
| Class 18 - The Posterior Leg.pptx | Class 18 Dissection Guide - The Posterior Leg.pptx | Lecture 12 - Posterior Leg and Plantar Surface of Foot | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | 0.31 | yes |
| Class 19 - The Anterolateral Leg and Ankle.pptx | Class 19 Dissection Guide - The Anterolateral Leg and Ankle.pptx | Lecture 10 - Anterior and Lateral Leg | Lecture 10 - Anterior and Lateral Leg - Notes.docx | Lecture 10 - Anterior and Lateral Leg - Notes.docx | 0.41 | yes |
| Class 20 - The Foot.pptx | Class 20 Dissection Guide - The Foot.pptx | Lecture 12 - Posterior Leg and Plantar Surface of Foot | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | Lecture 12 - Posterior Leg and Plantar Surface of Foot - Notes.docx | 0.30 | yes |
| Class 24 - The Anterolateral Thoracoabdominal Wall.pptx | Class 24 Dissection Guide - The Anterolateral Thoracoabdominal Wall.pptx | Lecture 16 - Anterolateral Thoracoabdominal Wall | Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | Lecture 16 - Anterolateral Thoracoabdominal Wall script.docx | 0.35 | yes |
| Class 25 - The Pleural Cavities and Lungs.pptx | Class 25 Dissection Guide - The Pleural Cavities and Lungs.pptx | unmatched in v1 | - | Lecture 18 - Pleural Cavity and Lungs - Notes.docx | 0.35 | unmapped in v1 |
| Class 26 - The Mediastinum and Heart.pptx | Class 26 Dissection Guide - The Mediastinum and Heart.pptx | unmatched in v1 | - | Lecture 19 - The Heart - Notes.docx | 0.33 | unmapped in v1 |
| Class 27 - The Digestive Tract.pptx | Class 27 Dissection Guide - The Digestive Tract.pptx | ANA407 Class 28 - The Posterior Abdominal Wall | Lecture 20 - The Digestive System - Notes.docx | Lecture 20 - The Digestive System - Notes.docx | 0.42 | yes |
| Class 28 - The Posterior Abdominal Wall.pptx | Class 28 Dissection Guide - The Posterior Abdominal Wall.pptx | unmatched in v1 | - | Lecture 21 - The Posterior Abdominal Wall - Notes.docx | 0.35 | unmapped in v1 |
| Class 29 - The Triangles of the Neck.pptx | Class 29 Dissection Guide - The Triangles of the Neck.pptx | Lecture 14 - Anterior Triangle of the Neck | Lecture 22 - Anterior Triangle of the Neck - Notes.docx | Lecture 22 - Anterior Triangle of the Neck - Notes.docx | 0.38 | yes |
| Class 30 - The Skull, Scalp, and Face.pptx | Class 30 Dissection Guide - The Skull, Scalp, and Face.pptx | Lecture 15 - Face and Parotid Region | Lecture 23 - Skull, Scalp, and Face - Notes.docx | Lecture 23 - Skull, Scalp, and Face - Notes.docx | 0.31 | yes |
| Class 31 - Craniectomy and Brain.pptx | Class 31 Dissection Guide - Craniectomy and Brain Removal.pptx | Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges | - | Lecture 23 - Skull, Scalp, and Face - Notes.docx | 0.20 | NO |
| Class 32 - Temporal and Infratemporal Regions.pptx | Class 32 Dissection Guide - Temporal and Infratemporal Regions.pptx | Lecture 16 - Temporal, Masseteric, and Infratemporal Region | Lecture 26 - The Infratemporal Fossa - Notes.docx | Lecture 26 - The Infratemporal Fossa - Notes.docx | 0.36 | yes |
| Class 33 - The Orbit.pptx | Class 33 Dissection Guide - The Orbit.pptx | unmatched in v1 | - | ANA407 Class 33 - The Orbit - Notes.docx | 0.33 | unmapped in v1 |
| Class 34 - The Oronasal Cavities.pptx | Class 33 Dissection Guide - The Oronasal Cavities.pptx | Lecture 22 - Oral Cavity | ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | ANA407 Class 34 - Nose, Mouth, Pharynx, and Larynx.docx | 0.36 | yes |

### Proposed changes to the map

- **Class 25 - The Pleural Cavities and Lungs.pptx**: v1 had it unmatched; by content it belongs with **Lecture 18 - Pleural Cavity and Lungs - Notes.docx** (0.35).
- **Class 26 - The Mediastinum and Heart.pptx**: v1 had it unmatched; by content it belongs with **Lecture 19 - The Heart - Notes.docx** (0.33).
- **Class 28 - The Posterior Abdominal Wall.pptx**: v1 had it unmatched; by content it belongs with **Lecture 21 - The Posterior Abdominal Wall - Notes.docx** (0.35).
- **Class 31 - Craniectomy and Brain.pptx**: v1 map said *Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges* (now **); by content it belongs with **Lecture 23 - Skull, Scalp, and Face - Notes.docx** (0.20; weak).
- **Class 33 - The Orbit.pptx**: v1 had it unmatched; by content it belongs with **ANA407 Class 33 - The Orbit - Notes.docx** (0.33).

## Next (after you confirm)

Per-section diff (`reports/revision_diff.md`), build v2 on a COPY of the index, fact-check flags, knock-on effects. Versioning plan: every chunk gets `doc_id` (stable per document: the v1 file's id; a v2 file that absorbed several v1 files gets its own id, listed with the v1 ids it replaces), `version` (1 = current files, 2 = revised files) and `section_id` (`<doc_id>#<heading path>`), so Chroma can delete by `doc_id` and add the v2 chunks.

## Final decisions as applied

1. **Lecture 17 (Cranial Fossa, Dura, Sinuses and Meninges)**: its key terms are absent from the revised notes (falx, tentorium, dural venous sinus, superior sagittal: no hit). Kept searchable and labelled "Earlier version, not in revised notes" in sources and answers; listed in `reports/questions_for_inglis.md`.
2. **Class 33 / 34 guides**: the two earlier oronasal guides are one revised guide (Class 34); student progress from both was mapped to it by station content.
3. **Class 31 (Craniectomy)**: never mapped to Lecture 23. Mapped to lecture 17 - cranial fossa, dura, sinuses and meninges (earlier version) (score 0.37, next 0.17). Scores: {'Lecture 17 - Cranial Fossa, Dura, Sinuses and Meninges (earlier version)': 0.37, 'Lecture 23 - Skull, Scalp, and Face': 0.17, 'Lecture 24 - Cranial Nerves': 0.16, 'Lecture 26 - The Infratemporal Fossa': 0.13, 'ANA407 Class 33 - The Orbit': 0.11}.
4. **Accepted merges and rewrites**: Lecture 16 (Posterior Thigh) into revised Lecture 11; Larynx, Nasal Cavity and Oral Cavity into ANA407 Class 34; Anterior Triangle and Face/Parotid into revised Lectures 22 and 23. The one other match under 50%, Lecture 16 (Anterolateral Thoracoabdominal Wall script) -> revised Lecture 16 (38% of its sections), was used and put to Dr. Inglis.
5. **Fact-check items** (733 from the first report): {'changed': 240, 'unchanged': 423, 'moved': 70}. Of the 90 confirmed factual: {'changed': 48, 'unchanged': 38, 'moved': 4}; of the 14 start-here: {'changed': 8, 'moved': 2, 'unchanged': 4}. New or changed sections were checked again (273 sections): their flags are tagged, not hidden (`NEW_REVISION_FLAGS`).
6. **Grants**: each student's old grants were mapped to the revised names; the 6 lectures that are new in the revision are granted to nobody until Dr. Inglis grants them (see `reports/decisions_log.md`, item 4).
