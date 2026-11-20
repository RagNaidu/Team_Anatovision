"""Statistics used by the accuracy report: Wilson intervals, Cohen's kappa with a bootstrap interval, confusion matrices, simple rates. No note text here."""
import math
import random
from collections import Counter

Z95 = 1.959963984540054


def wilson(k, n, z=Z95):
    """Wilson score interval for k successes in n trials -> (low, high). n == 0 -> (0.0, 1.0): nothing is known."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k, n):
    """{"k", "n", "p", "lo", "hi"}: a proportion with its Wilson 95% interval and the n it rests on."""
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "p": (k / n) if n else None, "lo": lo, "hi": hi}


def fmt_rate(r, digits=1):
    """'12/30 = 40.0% (95% CI 24.6-57.7%, n=30)'. n is always printed."""
    if not r["n"]:
        return "n=0 (no data)"
    pct = lambda x: f"{100 * x:.{digits}f}"
    return f"{r['k']}/{r['n']} = {pct(r['p'])}% (95% CI {pct(r['lo'])}-{pct(r['hi'])}%, n={r['n']})"


def confusion(pairs, labels):
    """pairs: [(human, model)] -> {human: {model: count}} over `labels` (rows = human, columns = model)."""
    out = {h: {m: 0 for m in labels} for h in labels}
    for h, m in pairs:
        if h in out and m in out[h]:
            out[h][m] += 1
    return out


def cohen_kappa(pairs, labels=None):
    """Cohen's kappa of [(a, b)] label pairs. Returns None when it is undefined (no pairs, or both raters used one single label)."""
    pairs = list(pairs)
    n = len(pairs)
    if n == 0:
        return None
    labels = list(labels or sorted({x for p in pairs for x in p}))
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum((ca[l] / n) * (cb[l] / n) for l in labels)
    if pe >= 1.0:
        return None
    return (po - pe) / (1 - pe)


def bootstrap_kappa(pairs, iterations=2000, seed=650, labels=None):
    """-> (kappa, low, high): the point estimate and a percentile 95% bootstrap interval (resampling pairs; undefined resamples are skipped)."""
    pairs = list(pairs)
    k = cohen_kappa(pairs, labels)
    if k is None or len(pairs) < 2:
        return k, None, None
    rng = random.Random(seed)
    vals = []
    for _ in range(iterations):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        v = cohen_kappa(sample, labels)
        if v is not None:
            vals.append(v)
    if len(vals) < max(20, iterations // 10):
        return k, None, None
    vals.sort()
    return k, vals[int(0.025 * len(vals))], vals[min(len(vals) - 1, int(0.975 * len(vals)))]


def recall_precision(pairs, positive):
    """Recall and precision of the model's label `positive` against the human's. pairs = [(human, model)]. Each is a rate() dict."""
    tp = sum(h == positive and m == positive for h, m in pairs)
    fn = sum(h == positive and m != positive for h, m in pairs)
    fp = sum(h != positive and m == positive for h, m in pairs)
    return rate(tp, tp + fn), rate(tp, tp + fp)


def mean_rank_reciprocal(ranks):
    """MRR of 1-based ranks (None = not found counts 0)."""
    ranks = list(ranks)
    if not ranks:
        return None
    return sum((1 / r) if r else 0.0 for r in ranks) / len(ranks)
