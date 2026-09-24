"""Training student 1, the brief reader, to reproduce the teacher's readings.

The student itself — what it does with a brief — lives in the product
(:mod:`pingala_intent.distilled.reader`), so a measured accuracy is a statement about the product
and not about a research script. This module only fits it and measures it.

**Numbers are chosen, not generated.** The numeric fields are filled by picking one of the numbers
the brief actually contains, so a training row is one candidate number and the label is "is this the
value of this field". The student's numbers are therefore exactly what the brief said, or absent: it
cannot answer 4.7 to a brief that says 4.6, which is what makes exact match a reachable target.

**Every other field is a small classifier** over word features of the brief: three-way ``true /
false / not said`` for the flags, a multiclass with an explicit *absent* class for the levels and
car access, one binary per named place, and up / down / absent per feel dimension.

Held-out items are not read here at all — not for the vocabulary, not for a leaf, not for the number
of trees.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from pingala_intent.distilled.reader import (
    ABSENT,
    DIMENSIONS,
    ENUM_FIELDS,
    FLAG_FIELDS,
    MEASURABLE,
    NUMERIC_FIELDS,
    PLACE_SLUGS,
    STUDENT,
    Head,
    ReaderModel,
    density_tier,
    exact_match,
    load,
    measurable,
    save,
    style_class,
)
from pingala_intent.distilled.text import (
    Vocabulary,
    candidate_vocabulary,
    candidates,
    matches,
    place_slug,
)

from pingala_rnd.distil.trees import Binner, Grid, fit_classifier


def _fit_head(x: np.ndarray, labels: Sequence[str], **kw: Any) -> Head | None:
    """One head, or ``None`` when there is nothing to learn (one class, or too few rows)."""
    if x.shape[0] < 30 or len(set(labels)) < 2:
        return None
    binner = Binner.fit(x)
    xb = binner.apply(x)
    clf, _ = fit_classifier(Grid.of(xb, binner.n_bins), list(labels), **kw)
    return Head(binner, clf)


def train(items: Sequence[Mapping[str, Any]], labels: Mapping[str, Mapping[str, Any]], *,
          teacher_model: str = "", teacher_prompt: str = "", rounds: int = 80, rate: float = 0.2,
          max_depth: int = 3, min_leaf: int = 4) -> tuple[ReaderModel, dict[str, Any]]:
    """Fit the reader on the **training** split of the teacher's readings.

    Held-out items are not read here at all — not for the vocabulary, not for a leaf, not for the
    number of trees.
    """
    rows = [(i, labels[i["id"]]["signals"]) for i in items
            if i["split"] == "train" and i["id"] in labels
            and isinstance(labels[i["id"]].get("signals"), Mapping)]
    if not rows:
        raise ValueError("no training readings")
    texts = [str(i["brief"]["text"]) for i, _ in rows]
    model = ReaderModel(words=Vocabulary.fit(texts), numbers=candidate_vocabulary(texts),
                        teacher_model=teacher_model, teacher_prompt=teacher_prompt,
                        trained_on=len(rows))
    kw = {"rounds": rounds, "rate": rate, "max_depth": max_depth, "min_leaf": min_leaf}
    info: dict[str, Any] = {"rows": len(rows), "words": len(model.words),
                            "number_features": len(model.numbers), "heads": {}}

    # the numeric fields: one row per candidate number, yes when it is the field's value
    for name in NUMERIC_FIELDS:
        xs: list[np.ndarray] = []
        ys: list[str] = []
        for item, signals in rows:
            wanted = signals.get(name)
            has = isinstance(wanted, int | float) and not isinstance(wanted, bool)
            for cand in candidates(str(item["brief"]["text"])):
                xs.append(model.numbers.row(cand.features()))
                ys.append("yes" if has and matches(name, float(wanted), cand.value) else "no")
        if not xs:
            info["heads"][name] = {"skipped": "no numbers in any training brief"}
            continue
        head = _fit_head(np.vstack(xs), ys, **kw)
        info["heads"][name] = ({"candidates": len(ys), "positives": ys.count("yes")}
                               if head else {"skipped": "nothing to learn",
                                             "positives": ys.count("yes")})
        if head:
            model.numeric[name] = head

    x_text = model.words.matrix(texts)
    for name, allowed in ENUM_FIELDS.items():
        ys = [str(s[name]) if s.get(name) in allowed or str(s.get(name)) in allowed else ABSENT
              for _, s in rows]
        head = _fit_head(x_text, ys, **kw)
        info["heads"][name] = ({"classes": sorted(set(ys))} if head
                               else {"skipped": "one class only", "classes": sorted(set(ys))})
        if head:
            model.enums[name] = head
    for name in FLAG_FIELDS:
        ys = [ABSENT if s.get(name) is None else ("true" if s[name] else "false")
              for _, s in rows]
        head = _fit_head(x_text, ys, **kw)
        if head:
            model.flags[name] = head
        info["heads"][name] = ({"classes": sorted(set(ys))} if head
                               else {"skipped": "one class only"})
    for slug in PLACE_SLUGS:
        ys = ["yes" if slug in {place_slug(str(p)) for p in (s.get("precedent_places") or [])}
              else "no" for _, s in rows]
        head = _fit_head(x_text, ys, **kw)
        if head:
            model.places[slug] = head
        info["heads"][f"place:{slug}"] = {"positives": ys.count("yes"),
                                          "trained": head is not None}
    for dim in DIMENSIONS:
        ys = []
        for _, s in rows:
            got = next((str(f.get("direction")) for f in (s.get("feel") or [])
                        if isinstance(f, Mapping) and str(f.get("dimension")) == dim), ABSENT)
            ys.append(got if got in ("up", "down") else ABSENT)
        head = _fit_head(x_text, ys, **kw)
        if head:
            model.feel[dim] = head
        info["heads"][f"feel:{dim}"] = {"said": sum(1 for y in ys if y != ABSENT),
                                        "trained": head is not None}
    return model, info


# ------------------------------------------------------------------------------ measuring


def compare(readers: Mapping[str, Any], items: Sequence[Mapping[str, Any]],
            labels: Mapping[str, Mapping[str, Any]], *, split: str = "heldout") -> dict[str, Any]:
    """Exact match per attribute for each named reader against the teacher, on one split.

    ``readers`` maps a name to ``text -> signals dict``. The teacher's own reading is the reference;
    :func:`against_truth` scores the teacher itself against the brief grammar's ground truth, which
    is the check that keeps this honest.
    """
    chosen = [i for i in items if i["split"] == split and i["id"] in labels
              and isinstance(labels[i["id"]].get("signals"), Mapping)]
    out: dict[str, Any] = {"split": split, "rows": len(chosen), "readers": {}}
    for name, read in readers.items():
        hits: dict[str, int] = dict.fromkeys(MEASURABLE, 0)
        whole = 0
        for item in chosen:
            want = labels[item["id"]]["signals"]
            got = read(str(item["brief"]["text"]))
            per = exact_match(got, want)
            for attribute, ok in per.items():
                hits[attribute] += int(ok)
            whole += int(all(per.values()))
        n = len(chosen) or 1
        out["readers"][name] = {
            "per_attribute": {k: round(v / n, 4) for k, v in hits.items()},
            "mean": round(sum(hits.values()) / (n * len(MEASURABLE)), 4),
            "every_attribute": round(whole / n, 4),
        }
    return out


def against_truth(items: Sequence[Mapping[str, Any]],
                  readings: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """How often a reading matches the brief grammar's **ground truth**, per stated key.

    This is the guardrail made visible: the grammar knows what each brief states, so where the
    teacher and the measurement disagree, the measurement is right and the teacher is wrong.
    """
    keys = {"fsi": "fsi_target", "height_max_m": "height_max_m", "storeys_max": "storeys_max",
            "open_space_min": "open_space_share"}
    counts: dict[str, dict[str, int]] = {k: {"stated": 0, "read": 0, "exact": 0} for k in keys}
    invented: dict[str, int] = dict.fromkeys(keys, 0)
    for item in items:
        signals = readings.get(item["id"])
        if not isinstance(signals, Mapping):
            continue
        stated = (item["brief"].get("stated") or {})
        for key, name in keys.items():
            truth = stated.get(key)
            got = signals.get(name)
            has_got = isinstance(got, int | float) and not isinstance(got, bool)
            if isinstance(truth, int | float) and not isinstance(truth, bool):
                counts[key]["stated"] += 1
                counts[key]["read"] += int(has_got)
                counts[key]["exact"] += int(has_got and abs(float(got) - float(truth)) < 1e-6)
            elif has_got:
                invented[key] += 1
    return {
        "per_key": {k: {**v, "recall": round(v["read"] / v["stated"], 4) if v["stated"] else None,
                        "exact": round(v["exact"] / v["stated"], 4) if v["stated"] else None}
                    for k, v in counts.items()},
        "said_when_the_brief_did_not": invented,
    }


def self_consistency(read: Any, paraphrases: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """Whether every paraphrase of a brief reads to the same density tier and style class.

    ``paraphrases`` maps a brief's own text to its paraphrases. A brief counts as consistent when
    all of its readings (the original and every paraphrase) agree.
    """
    tiers_ok = styles_ok = both_ok = 0
    groups = 0
    detail: list[dict[str, Any]] = []
    for original, variants in sorted(paraphrases.items()):
        texts = [original, *variants]
        if len(texts) < 2:
            continue
        groups += 1
        readings = [read(t) for t in texts]
        tiers = {density_tier(r) for r in readings}
        styles = {style_class(r) for r in readings}
        tiers_ok += int(len(tiers) == 1)
        styles_ok += int(len(styles) == 1)
        both_ok += int(len(tiers) == 1 and len(styles) == 1)
        if len(tiers) > 1 or len(styles) > 1:
            detail.append({"brief": original[:120], "tiers": sorted(tiers),
                           "styles": sorted(styles), "n": len(texts)})
    n = groups or 1
    return {
        "briefs": groups,
        "density_tier": round(tiers_ok / n, 4),
        "style_class": round(styles_ok / n, 4),
        "both": round(both_ok / n, 4),
        "disagreements": detail[:20],
    }


__all__ = [
    "MEASURABLE",
    "STUDENT",
    "ReaderModel",
    "against_truth",
    "compare",
    "density_tier",
    "load",
    "measurable",
    "save",
    "self_consistency",
    "style_class",
    "train",
]
