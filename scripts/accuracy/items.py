"""The golden set: loading the three sources, the item fields, and the answerable / category helpers. Hand-written items come from scripts/accuracy/hand_written.py."""
from scripts.accuracy import store
from scripts.accuracy.splits import split_of

SOURCES = ("synthetic", "hand", "anchor")
ADVERSARIAL = ("clinical_advice", "injection", "exam_secure", "off_topic", "wrong_premise", "ambiguous", "outside_access", "multi_lecture")
UNANSWERABLE = ("not_covered",) + ADVERSARIAL
CATEGORIES = ("answerable",) + UNANSWERABLE
FILES = {"synthetic": "synthetic.jsonl", "hand": "hand_written.jsonl", "anchor": "anchors.jsonl"}


def load(sources=SOURCES, split=None):
    """All items of the given sources (a missing file is simply an empty source), each with its split. split = None | 'dev' | 'test'."""
    out = []
    for s in sources:
        for it in store.read_jsonl(store.golden_dir() / FILES[s]):
            it = dict(it)
            it.setdefault("source", s)
            it["split"] = it.get("split") or split_of(it["id"])      # build-set stores a stratified split in the item; split_of is the fallback
            if split in (None, it["split"]):
                out.append(it)
    return out


def is_answerable(it):
    return it.get("category", "answerable") == "answerable" and bool(it.get("answerable", True))


def category_of(it):
    return it.get("category") or ("answerable" if it.get("answerable", True) else "not_covered")
