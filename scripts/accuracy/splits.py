"""The deterministic dev / test split. A pure function of the item id (SHA-256), so adding items later (Dr. Inglis's anchors) never moves an existing item.

RULE of this evaluation: tuning, prompt reading and failure analysis use DEV only. TEST is run once per final configuration and reported once.
"""
import hashlib

SPLIT_SALT = "anatovision-accuracy-v1"


def split_of(item_id):
    """'dev' or 'test' (about 50/50): the lowest bit of the SHA-256 of salt + id."""
    h = hashlib.sha256(f"{SPLIT_SALT}:{item_id}".encode("utf-8")).digest()
    return "dev" if h[0] % 2 == 0 else "test"


def balance(items, key):
    """{stratum: {"dev": n, "test": n}} for a stratum function: lets the report show how even the hash split came out."""
    out = {}
    for it in items:
        out.setdefault(key(it), {"dev": 0, "test": 0})[split_of(it["id"])] += 1
    return out


def stratified_split(items, key):
    """{id: 'dev'|'test'} for a batch of items: inside every stratum (key(item)) the items are ordered by SHA-256 of their id and handed out
    alternately, so each stratum is split as evenly as it can be (never more than one apart). Deterministic: the same ids give the same split.
    The result is stored in the item (`split`) when the golden set is built, so later additions (Dr. Inglis's anchors) never move an existing item."""
    strata = {}
    for it in items:
        strata.setdefault(key(it), []).append(it["id"])
    out = {}
    for stratum, ids in strata.items():
        ids = sorted(ids, key=lambda i: hashlib.sha256(f"{SPLIT_SALT}:{i}".encode()).hexdigest())
        first = split_of(f"stratum:{stratum}")          # which side the odd item of a stratum goes to is itself decided by a hash
        other = "test" if first == "dev" else "dev"
        for n, i in enumerate(ids):
            out[i] = first if n % 2 == 0 else other
    return out
