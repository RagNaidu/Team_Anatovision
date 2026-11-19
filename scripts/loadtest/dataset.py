"""A SYNTHETIC course for the load test: ~24 short lectures of generic textbook anatomy written for this file (no text from Dr. Inglis's notes, none from OpenStax),
a real search index over them (bge-small embeddings, Chroma, BM25, exactly the production layout), and the questions Locust asks.

    python -m scripts.loadtest.dataset /tmp/anatovision-loadtest/base          # builds <dir>/data/... and <dir>/questions.json

The index is built with the real local embedding model (HF_HUB_OFFLINE=1: no network), so every ask in the load test pays the real CPU cost of embedding the question
and searching. What is synthetic is only the corpus.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MUSCLES = [  # name, region, origin, insertion, action, nerve
    ("sartorius", "thigh", "the anterior superior iliac spine", "the upper medial tibia", "flexes, abducts and laterally rotates the hip and flexes the knee", "femoral nerve"),
    ("rectus femoris", "thigh", "the anterior inferior iliac spine", "the tibial tuberosity through the patellar tendon", "flexes the hip and extends the knee", "femoral nerve"),
    ("gluteus maximus", "gluteal region", "the ilium, sacrum and coccyx", "the iliotibial tract and the gluteal tuberosity", "extends and laterally rotates the hip", "inferior gluteal nerve"),
    ("gluteus medius", "gluteal region", "the outer surface of the ilium", "the greater trochanter", "abducts the hip and holds the pelvis level in walking", "superior gluteal nerve"),
    ("piriformis", "gluteal region", "the anterior sacrum", "the greater trochanter", "laterally rotates the extended hip", "nerve to piriformis"),
    ("biceps femoris", "posterior thigh", "the ischial tuberosity and the linea aspera", "the head of the fibula", "extends the hip and flexes the knee", "sciatic nerve"),
    ("gastrocnemius", "calf", "the femoral condyles", "the calcaneus through the calcaneal tendon", "plantarflexes the ankle and flexes the knee", "tibial nerve"),
    ("tibialis anterior", "anterior leg", "the lateral tibia", "the medial cuneiform and first metatarsal", "dorsiflexes and inverts the foot", "deep fibular nerve"),
    ("deltoid", "shoulder", "the clavicle, acromion and scapular spine", "the deltoid tuberosity", "abducts the arm", "axillary nerve"),
    ("supraspinatus", "shoulder", "the supraspinous fossa", "the greater tubercle", "starts abduction of the arm", "suprascapular nerve"),
    ("infraspinatus", "shoulder", "the infraspinous fossa", "the greater tubercle", "laterally rotates the arm", "suprascapular nerve"),
    ("subscapularis", "shoulder", "the subscapular fossa", "the lesser tubercle", "medially rotates the arm", "subscapular nerves"),
    ("biceps brachii", "arm", "the supraglenoid tubercle and the coracoid process", "the radial tuberosity", "flexes the elbow and supinates the forearm", "musculocutaneous nerve"),
    ("triceps brachii", "arm", "the infraglenoid tubercle and the humerus", "the olecranon", "extends the elbow", "radial nerve"),
    ("brachialis", "arm", "the anterior humerus", "the ulnar tuberosity", "flexes the elbow", "musculocutaneous nerve"),
    ("pronator teres", "forearm", "the medial epicondyle", "the middle of the radius", "pronates the forearm", "median nerve"),
    ("flexor carpi ulnaris", "forearm", "the medial epicondyle and the olecranon", "the pisiform", "flexes and adducts the wrist", "ulnar nerve"),
    ("abductor pollicis brevis", "hand", "the flexor retinaculum and the scaphoid", "the base of the thumb's proximal phalanx", "abducts the thumb", "median nerve"),
    ("adductor pollicis", "hand", "the capitate and the third metacarpal", "the base of the thumb's proximal phalanx", "adducts the thumb", "ulnar nerve"),
    ("abductor digiti minimi", "hand", "the pisiform", "the base of the little finger's proximal phalanx", "abducts the little finger", "ulnar nerve"),
    ("masseter", "face", "the zygomatic arch", "the angle and ramus of the mandible", "elevates the mandible", "mandibular nerve"),
    ("temporalis", "face", "the temporal fossa", "the coronoid process", "elevates and retracts the mandible", "mandibular nerve"),
    ("sternocleidomastoid", "neck", "the sternum and the clavicle", "the mastoid process", "turns the head to the opposite side and flexes the neck", "accessory nerve"),
    ("trapezius", "back", "the occipital bone and the spinous processes", "the clavicle, acromion and scapular spine", "elevates, retracts and rotates the scapula", "accessory nerve"),
    ("latissimus dorsi", "back", "the lower spinous processes and the iliac crest", "the floor of the intertubercular groove", "extends, adducts and medially rotates the arm", "thoracodorsal nerve"),
    ("diaphragm", "thorax", "the xiphoid, the lower ribs and the lumbar vertebrae", "the central tendon", "is the main muscle of inspiration", "phrenic nerve"),
    ("external oblique", "abdomen", "the lower eight ribs", "the linea alba and the iliac crest", "compresses the abdomen and flexes the trunk", "lower intercostal nerves"),
    ("rectus abdominis", "abdomen", "the pubic crest", "the xiphoid process and the fifth to seventh costal cartilages", "flexes the trunk", "lower intercostal nerves"),
    ("psoas major", "posterior abdominal wall", "the lumbar vertebrae", "the lesser trochanter", "flexes the hip", "lumbar plexus branches"),
    ("stapedius", "middle ear", "the pyramidal eminence", "the neck of the stapes", "dampens loud sounds", "facial nerve"),
]
NERVES = [  # name, supplies, course, branches
    ("median nerve", "the flexors of the forearm and the thenar muscles", "passes through the carpal tunnel deep to the flexor retinaculum", "the recurrent branch and the palmar digital branches"),
    ("ulnar nerve", "the hypothenar muscles and most interossei", "passes behind the medial epicondyle and through the guyon canal", "the deep branch and the superficial branch"),
    ("radial nerve", "the extensors of the arm and forearm", "winds around the humerus in the radial groove", "the posterior interosseous nerve and the superficial branch"),
    ("axillary nerve", "the deltoid and teres minor", "passes through the quadrangular space", "the superior lateral brachial cutaneous nerve"),
    ("musculocutaneous nerve", "the flexors of the arm", "pierces coracobrachialis", "the lateral cutaneous nerve of the forearm"),
    ("femoral nerve", "the quadriceps and sartorius", "passes under the inguinal ligament lateral to the femoral artery", "the saphenous nerve and muscular branches"),
    ("obturator nerve", "the adductor muscles of the thigh", "passes through the obturator canal", "anterior and posterior divisions"),
    ("sciatic nerve", "the posterior thigh muscles and all muscles below the knee", "leaves the pelvis through the greater sciatic foramen below piriformis", "the tibial nerve and the common fibular nerve"),
    ("tibial nerve", "the calf muscles and the sole of the foot", "descends through the popliteal fossa and behind the medial malleolus", "the medial and lateral plantar nerves"),
    ("common fibular nerve", "the muscles of the anterior and lateral leg", "winds around the neck of the fibula", "the superficial and deep fibular nerves"),
    ("phrenic nerve", "the diaphragm", "descends on the anterior scalene and in front of the lung root", "pericardial and diaphragmatic branches"),
    ("vagus nerve", "the heart, lungs and most of the gut", "descends in the carotid sheath and passes through the diaphragm with the oesophagus", "the recurrent laryngeal nerve"),
    ("facial nerve", "the muscles of facial expression", "leaves the skull through the stylomastoid foramen", "temporal, zygomatic, buccal, mandibular and cervical branches"),
    ("trigeminal nerve", "the skin of the face and the muscles of mastication", "has ophthalmic, maxillary and mandibular divisions", "the lingual nerve and the inferior alveolar nerve"),
    ("accessory nerve", "sternocleidomastoid and trapezius", "enters the neck through the jugular foramen", "cranial and spinal roots"),
    ("hypoglossal nerve", "the muscles of the tongue", "leaves the skull through the hypoglossal canal", "the nerve to thyrohyoid"),
    ("chorda tympani", "taste from the front of the tongue", "crosses the middle ear between the malleus and incus", "no named branches"),
    ("pudendal nerve", "the perineum", "leaves the pelvis through the greater sciatic foramen and re-enters through the lesser", "the inferior rectal nerve and the perineal nerve"),
]
ARTERIES = [  # name, arises, supplies, relation
    ("femoral artery", "the external iliac artery at the inguinal ligament", "the lower limb", "lies medial to the femoral nerve and lateral to the femoral vein"),
    ("popliteal artery", "the femoral artery at the adductor hiatus", "the knee and the leg", "lies deep in the popliteal fossa"),
    ("axillary artery", "the subclavian artery at the lateral border of the first rib", "the shoulder and the upper arm", "is crossed by the pectoralis minor"),
    ("brachial artery", "the axillary artery at the teres major", "the arm and the forearm", "lies medial to the biceps tendon in the cubital fossa"),
    ("radial artery", "the brachial artery in the cubital fossa", "the lateral forearm and the hand", "is felt at the wrist lateral to flexor carpi radialis"),
    ("ulnar artery", "the brachial artery in the cubital fossa", "the medial forearm and the hand", "enters the hand with the ulnar nerve"),
    ("profunda femoris", "the femoral artery below the inguinal ligament", "the muscles of the thigh", "gives the perforating arteries"),
    ("internal carotid artery", "the common carotid artery at the upper border of the thyroid cartilage", "the brain and the orbit", "enters the skull through the carotid canal"),
    ("external carotid artery", "the common carotid artery", "the face, scalp and neck", "gives the facial and maxillary arteries"),
    ("coronary arteries", "the ascending aorta above the aortic valve", "the heart muscle", "run in the atrioventricular and interventricular grooves"),
    ("abdominal aorta", "the aortic hiatus of the diaphragm", "the abdomen and pelvis", "lies left of the midline in front of the vertebrae"),
    ("inferior epigastric artery", "the external iliac artery", "the rectus abdominis", "forms the medial boundary of the deep inguinal ring"),
]
REGIONS = [  # name, boundaries, contents
    ("femoral triangle", "the inguinal ligament above, the sartorius laterally and the adductor longus medially", "the femoral nerve, artery and vein and the deep inguinal lymph nodes"),
    ("popliteal fossa", "biceps femoris and the semimembranosus above and the two heads of gastrocnemius below", "the tibial nerve, the popliteal vein and the popliteal artery"),
    ("carpal tunnel", "the carpal bones behind and the flexor retinaculum in front", "the median nerve and nine flexor tendons"),
    ("cubital fossa", "the pronator teres medially, brachioradialis laterally and a line between the epicondyles above", "the biceps tendon, the brachial artery and the median nerve"),
    ("axilla", "the pectoral muscles in front, subscapularis behind, the humerus laterally and the chest wall medially", "the axillary vessels, the brachial plexus and lymph nodes"),
    ("quadrangular space", "teres minor above, teres major below, the long head of triceps medially and the humerus laterally", "the axillary nerve and the posterior circumflex humeral artery"),
    ("adductor canal", "sartorius in front, vastus medialis laterally and adductor longus and magnus behind", "the femoral artery and vein, the saphenous nerve and the nerve to vastus medialis"),
    ("inguinal canal", "the external oblique aponeurosis in front, the transversalis fascia behind, the inguinal ligament below", "the spermatic cord or the round ligament and the ilioinguinal nerve"),
    ("middle ear", "the tympanic membrane laterally and the labyrinthine wall medially", "the malleus, incus and stapes, the stapedius and the chorda tympani"),
    ("cavernous sinus", "the sphenoid body medially and the temporal dura laterally", "the internal carotid artery and the abducens nerve, with cranial nerves three, four and five in the lateral wall"),
    ("pterygopalatine fossa", "the maxilla in front, the pterygoid process behind and the palatine bone medially", "the maxillary nerve, the pterygopalatine ganglion and the maxillary artery"),
    ("pericardial cavity", "the fibrous pericardium outside and the heart inside", "a thin layer of serous fluid between the parietal and visceral layers"),
]
TOPIC_UNANSWERABLE = ["What is the capital of France?", "Who won the 2022 World Cup?", "What is the dose of amoxicillin for a child?", "How do I fix a flat bicycle tyre?", "What is the best pizza topping?"]
NOT_IN_COURSE = ["What is the structure of the pancreatic islets?", "Describe the layers of the retina.", "What are the stages of mitosis?", "How does the nephron concentrate urine?"]


def sections():
    """-> [(lecture title, [(h1, h2, body)])]: 24 lectures."""
    lectures = []
    def add(title, items):
        lectures.append((title, items))
    for i in range(0, len(MUSCLES), 4):
        items = []
        for name, region, origin, ins, action, nerve in MUSCLES[i:i + 4]:
            items.append((name.title(), "Attachments and actions", f"The {name} is a muscle of the {region}. The {name} arises from {origin} and is inserted into {ins}. The action of the {name} is that it {action}. The {name} is supplied by the {nerve}."))
        add(f"Lecture {len(lectures) + 1:02d} - Muscles of the {MUSCLES[i][1].title()} and Related Regions", items)
    for i in range(0, len(NERVES), 3):
        items = []
        for name, supplies, course, branches in NERVES[i:i + 3]:
            items.append((name.title(), "Course and supply", f"What does the {name} supply? The {name} supplies {supplies}. The {name} {course}. Its branches include {branches}."))
        add(f"Lecture {len(lectures) + 1:02d} - Nerves: {NERVES[i][0].title()} and Others", items)
    for i in range(0, len(ARTERIES), 3):
        items = []
        for name, arises, supplies, relation in ARTERIES[i:i + 3]:
            items.append((name.title(), "Origin and distribution", f"The {name} arises from {arises}. The {name} supplies {supplies}. The {name} {relation}."))
        add(f"Lecture {len(lectures) + 1:02d} - Arteries: {ARTERIES[i][0].title()} and Others", items)
    for i in range(0, len(REGIONS), 3):
        items = []
        for name, bounds, contents in REGIONS[i:i + 3]:
            items.append((name.title(), "Boundaries and contents", f"What are the boundaries and contents of the {name}? The boundaries of the {name} are {bounds}. The contents of the {name} are {contents}."))
        add(f"Lecture {len(lectures) + 1:02d} - Regions: {REGIONS[i][0].title()} and Others", items)
    return lectures


def questions():
    """~60 varied questions: answerable (templates over the same topics), a few not in the course, a few off-topic."""
    qs = []
    for name, region, origin, ins, action, nerve in MUSCLES[:14]:
        qs += [f"What does the {name} do?", f"What nerve supplies the {name}?"][: 1 + (len(qs) % 2)]
    for name, *_ in NERVES[:8]:
        qs.append(f"What does the {name} supply?")
    for name, *_ in ARTERIES[:6]:
        qs.append(f"Where does the {name} arise and what does it supply?")
    for name, *_ in REGIONS[:10]:
        qs.append(f"What are the boundaries and contents of the {name}?")
    qs += [f"How do I find the {n} in the lab?" for n in ("femoral nerve", "sciatic nerve", "median nerve")]
    qs += NOT_IN_COURSE[:3] + TOPIC_UNANSWERABLE[:3]
    return qs


def build(base, index=True):
    base = Path(base)
    data = base / "data"
    for d in ("processed", "reports"):
        (data / d).mkdir(parents=True, exist_ok=True)
    from src import notes_manager as NM
    from src.ingest import revision as R
    recs, order = [], 0
    for li, (title, items) in enumerate(sections(), 1):
        lid = f"L{li:02d}-synthetic"
        for j, (h1, h2, body) in enumerate(items, 1):
            recs.append(R.with_version(NM._record(lid, title, [h1, h2], body, j, f"synthetic-{li:02d}.docx"), 2))
    write = lambda p, rows: Path(p).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    write(data / "processed" / "sections.jsonl", recs)
    write(data / "processed" / "openstax_sections.jsonl", [])
    write(data / "processed" / "guide_chunks.jsonl", [])
    write(data / "processed" / "guide_slides.jsonl", [])
    (data / "dissection_guides_map.json").write_text(json.dumps({"generated": "", "zip": "synthetic", "guides": []}), encoding="utf-8")
    (data / "reports").joinpath("factcheck_all.json").write_text(json.dumps({"issues": []}), encoding="utf-8")
    (base / "questions.json").write_text(json.dumps({"answerable_and_not": questions(), "lecture_ids": sorted({r["lecture_id"] for r in recs})}), encoding="utf-8")
    if index:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from src.retrieval import index as ix
        ix.NOTES_PATH, ix.REFS_PATH = data / "processed" / "sections.jsonl", data / "processed" / "openstax_sections.jsonl"
        ix.GUIDES_PATH = data / "processed" / "guide_chunks.jsonl"
        ix.INDEX_DIR, ix.CHUNKS_PATH, ix.CHROMA_DIR = data / "index", data / "index" / "chunks.jsonl", data / "index" / "chroma"
        ix.ROOT = base                                  # only used to print a relative path
        ix.build_index()
    return base


if __name__ == "__main__":
    out = build(sys.argv[1] if len(sys.argv) > 1 else "/tmp/anatovision-loadtest/base")
    print("built", out, "sections:", sum(1 for _ in open(out / "data/processed/sections.jsonl")), "questions:", len(json.load(open(out / "questions.json"))["answerable_and_not"]))
