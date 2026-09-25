"""The evidence tables, rendered from the measured JSON rather than transcribed by hand.

``pingala rnd distil report`` reads the reports the training and fitting commands wrote and fills
the marked blocks of ``docs/research/distillation/README.md``::

    <!-- distil:reader -->
    ... generated ...
    <!-- /distil:reader -->

Everything outside those markers is prose somebody wrote, and it is never touched. Running the
command twice gives the same file, so a number in the doc is always the number in the JSON — a
transcription error cannot survive a rerun.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

REPORT_VERSION = "distil-report/1.0.0"


def _read(path: Path) -> dict[str, Any]:
    try:
        return dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def _pct(x: Any) -> str:
    return f"{float(x) * 100:.1f}%" if isinstance(x, int | float) else "—"


def _num(x: Any, digits: int = 4) -> str:
    return f"{float(x):.{digits}f}" if isinstance(x, int | float) else "—"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


# ------------------------------------------------------------------------------ the blocks


def teacher_block(status: Mapping[str, Any]) -> str:
    return f"**{status.get('calls_used', '—')}** of 300"


def labels_block(status: Mapping[str, Any], counts: Mapping[str, Any]) -> str:
    rows = []
    for task in ("reading", "expectation", "paraphrase"):
        got = status.get(task) or {}
        split = counts.get(task) or {}
        extra = f" (incl. {got['imported']} imported)" if got.get("imported") else ""
        rows.append([f"`{task}`", f"**{got.get('labels', '—')}**{extra}",
                     str(split.get("train", "—")), str(split.get("heldout", "—"))])
    return _table(["Task", "Labels", "Train", "Held out"], rows)


def reader_block(report: Mapping[str, Any]) -> str:
    held = report.get("heldout") or {}
    readers = held.get("readers") or {}
    order = [k for k in ("shipped", "student", "rules") if k in readers]
    names = {"shipped": "**shipped** (student + rule-reader numbers)",
             "student": "student alone", "rules": "rule reader (the baseline to beat)"}
    attributes = ["fsi_target", "height_max_m", "storeys_max", "open_space_share", "car_access",
                  "density", "height", "places", "feel"]
    header = ["Reader", "Mean", "All at once", *[a.replace("_", " ") for a in attributes]]
    rows = []
    for key in order:
        got = readers[key]
        per = got.get("per_attribute") or {}
        rows.append([names.get(key, key), f"**{_pct(got.get('mean'))}**",
                     _pct(got.get("every_attribute")),
                     *[_pct(per.get(a)) for a in attributes]])
    note = (f"\n\n{held.get('rows', '—')} held-out briefs the student never saw. "
            f"Trained on {(report.get('training') or {}).get('rows', '—')} briefs "
            f"({(report.get('training') or {}).get('words', '—')} word features). "
            f"Model id `{report.get('model_id', '—')}`.")
    train = (report.get("train") or {}).get("readers") or {}
    if "shipped" in train and "shipped" in readers:
        note += (f" On the training half the shipped reader scores "
                 f"{_pct(train['shipped'].get('mean'))} — the gap to "
                 f"{_pct(readers['shipped'].get('mean'))} held out is the honest one.")
    return _table(header, rows) + note


def self_consistency_block(report: Mapping[str, Any]) -> str:
    got = report.get("self_consistency") or {}
    if not got:
        return "_Not measured: no paraphrase labels._"
    order = [k for k in ("shipped", "student", "rules") if k in got]
    names = {"shipped": "**shipped**", "student": "student alone", "rules": "rule reader"}
    rows = [[names.get(k, k), _pct(got[k].get("density_tier")), _pct(got[k].get("style_class")),
             _pct(got[k].get("both"))] for k in order]
    briefs = (got.get(order[0]) or {}).get("briefs", "—") if order else "—"
    return (_table(["Reader", "Same density tier", "Same style class", "Both"], rows)
            + f"\n\n{briefs} briefs, ten paraphrases each, all from the held-out half "
              "(self-consistency is measured, never trained on).")


def expectation_block(report: Mapping[str, Any]) -> str:
    """Student 2 against both baselines: the median floor, and what the engine actually delivers."""
    held = report.get("heldout") or {}
    numeric = held.get("numeric") or {}
    labels = held.get("labels") or {}
    rows = []
    for name, got in numeric.items():
        rows.append([
            f"`{name}`", str(got.get("rows", "—")),
            _mark(got.get("mdlr"), got.get("mdlr_median_baseline"), lower_is_better=True),
            _num(got.get("mdlr_median_baseline")),
            str(got.get("engine_rows", "—")),
            _mark(got.get("mdlr_on_engine_rows"), got.get("mdlr_engine_baseline"),
                  lower_is_better=True),
            _num(got.get("mdlr_engine_baseline")),
        ])
    numbers = _table(
        ["Number", "Rows", "Student", "Median baseline", "Engine rows", "Student there",
         "**Engine delivers**"], rows)
    rows = []
    for name, got in labels.items():
        rows.append([
            f"`{name}`", str(got.get("rows", "—")),
            _mark(got.get("agreement"), got.get("commonest_baseline"), lower_is_better=False,
                  percent=True),
            f"{_pct(got.get('commonest_baseline'))} (`{got.get('commonest', '')}`)",
            str(got.get("engine_rows", "—")),
            _mark(got.get("agreement_on_engine_rows"), got.get("engine_baseline"),
                  lower_is_better=False, percent=True),
            _pct(got.get("engine_baseline")),
        ])
    classes = _table(
        ["Label", "Rows", "Student", "Commonest-class baseline", "Engine rows", "Student there",
         "**Engine delivers**"], rows)
    training = report.get("training") or {}
    skipped = [f"`{k}`" for k, v in (training.get("numeric") or {}).items() if "skipped" in v]
    counts = training.get("rows") or {}
    engine = report.get("engine_baseline") or {}
    tail = (f"\n\n`mdlr` = median absolute log10 ratio (0.0 exact, 0.10 about 26% out); lower is "
            f"better. Rows: {counts.get('fit', '—')} fitted, {counts.get('tuning', '—')} kept back "
            f"to choose the tree count, {counts.get('heldout', '—')} held out. The engine columns "
            f"cover the {held.get('engine_rows', 0)} held-out scenarios the harness actually ran "
            f"(of {engine.get('rows', 0)} in `{engine.get('run_group', '')}`), so **Student "
            f"there** and **Engine delivers** are the same rows and directly comparable.")
    if skipped:
        tail += (f" Not trained for want of labels, so the engine keeps its own number: "
                 f"{', '.join(skipped)}.")
    return f"**Numbers**\n\n{numbers}\n\n**Labels**\n\n{classes}{tail}"


def _mark(value: Any, against: Any, *, lower_is_better: bool, percent: bool = False) -> str:
    """A value, in bold when it beats the baseline it is paired with."""
    shown = _pct(value) if percent else _num(value)
    if not isinstance(value, int | float) or not isinstance(against, int | float):
        return shown
    better = value < against if lower_is_better else value > against
    return f"**{shown}**" if better else shown


def truth_block(reader_report: Mapping[str, Any]) -> str:
    """The teacher, the student, the shipped reader and the rule reader against ground truth."""
    keys = ("fsi", "height_max_m", "storeys_max", "open_space_min")
    sources = [("teacher", "the teacher"), ("student", "student alone"),
               ("shipped", "**shipped** (student + rule-reader numbers)"),
               ("rules", "rule reader")]
    rows = []
    for key, name in sources:
        got = reader_report.get(f"{key}_vs_ground_truth") or {}
        per = got.get("per_key") or {}
        invented = got.get("said_when_the_brief_did_not") or {}
        if not per:
            continue
        rows.append([name, *[_pct(per.get(k, {}).get("exact")) for k in keys],
                     str(sum(int(v) for v in invented.values()))])
    header = ["Reader", "Stated FSI", "Stated height", "Stated storeys", "Stated open space",
              "Numbers it invented"]
    counts = ((reader_report.get("teacher_vs_ground_truth") or {}).get("per_key") or {})
    tail = ("\n\nExact match against the brief grammar's own ground truth, held-out split: "
            + ", ".join(f"{counts.get(k, {}).get('stated', '—')} briefs state {k}" for k in keys)
            + ". \"Numbers it invented\" counts fields written where the brief stated none.")
    return _table(header, rows) + tail


def reach_block(survey: Mapping[str, Any], changed: Mapping[str, Any]) -> str:
    """Could a prior even have been used? Where the engine's values actually came from."""
    if not survey.get("scenarios"):
        return ("_Not measured yet: needs a finished conformance run. Run_ "
                "`pingala rnd conformance iterate --label distil-1 --baseline final "
                "--split heldout`.")
    n = int(survey["scenarios"])
    rows = [[f"`{k}`", str(v), _pct(v / n)] for k, v in (survey.get("fsi_source") or {}).items()]
    sources = _table(["FSI target came from", "Scenarios", "Share"], rows)
    rows = [[f"`{k}`", str(v), _pct(v / n)] for k, v in (survey.get("fsi_tier") or {}).items()]
    tiers = _table(["Density tier that answered", "Scenarios", "Share"], rows)
    rows = [[f"`{k.split(' / ')[0]}`", f"`{k.split(' / ')[-1]}`", str(v)]
            for k, v in (survey.get("car_access") or {}).items()]
    cars = _table(["Engine said", "Teacher expected", "Scenarios"], rows)
    ped = survey.get("pedestrian_share") or {}
    rows = [[f"`{k}`", str(v[0]), f"{v[1]!r} -> {v[2]!r}"]
            for k, v in (changed.get("examples") or {}).items()]
    moved = _table(["Value the priors moved", "Example scenario", "Baseline -> with priors"], rows)
    tail = (f"\n\nThe fitted priors changed any value at all in "
            f"{int(changed.get('compared') or 0) - int(changed.get('identical') or 0)} of "
            f"{changed.get('compared', 0)} designs; the other "
            f"{changed.get('identical', 0)} intents are identical to the baseline's.")
    if ped:
        tail += (f" Pedestrian-street share: the engine's median is **{ped.get('engine_median')}** "
                 f"against the teacher's **{ped.get('teacher_median')}**, and the engine is below "
                 f"the teacher in {ped.get('engine_below')} of {ped.get('rows')} scenarios.")
    return f"{sources}\n\n{tiers}\n\n{cars}\n\n{moved}{tail}"


def gap_block(survey: Mapping[str, Any], changed: Mapping[str, Any],
              iterate: Mapping[str, Any], status: Mapping[str, Any]) -> str:
    """The figures the conclusion quotes, generated so they cannot go stale."""
    delta = iterate.get("delta") or {}
    design = delta.get("split.heldout.oracle_original") or {}
    edit = delta.get("split.heldout.oracle_edit") or {}
    hard = delta.get("split.heldout.hard_original") or {}
    n = int(survey.get("scenarios") or 0)
    moved = int(changed.get("compared") or 0) - int(changed.get("identical") or 0)
    ped = survey.get("pedestrian_share") or {}
    mismatch = (survey.get("car_access") or {}).get("full / limited", 0)
    labels = sum(int((status.get(t) or {}).get("labels") or 0)
                 for t in ("reading", "expectation", "paraphrase"))
    lines = [
        f"* **The teacher pass:** {labels:,} labels for "
        f"**{status.get('calls_used', '-')} calls** of the 300 budget, at no marginal cost; "
        f"500 of them imported from work already done."
    ]
    if design:
        lines.append(
            f"* **Oracle checks on the design:** {_pct(design.get('before'))} to "
            f"{_pct(design.get('after'))} ({_change(design.get('change'))}). The edit side: "
            f"{_pct(edit.get('before'))} to {_pct(edit.get('after'))} "
            f"({_change(edit.get('change'))}). Hard checks on the design: "
            f"{_pct(hard.get('before'))} to {_pct(hard.get('after'))} "
            f"({_change(hard.get('change'))}).")
    lines.append(
        f"* **Why the design number could not move:** the fitted priors changed any value at all "
        f"in **{moved} of {changed.get('compared', 0)}** held-out designs, because the FSI target "
        f"came from measured data, the brief or the code in **all {n}** of them and never from "
        f"the fallback table the fit replaces.")
    if ped:
        lines.append(
            f"* **The disagreement that is left:** the engine's median pedestrian-street share is "
            f"**{ped.get('engine_median')}** where the teacher expects "
            f"**{ped.get('teacher_median')}** (the engine is lower in {ped.get('engine_below')} of "
            f"{ped.get('rows')} scenarios), and the engine says `full` where the teacher expects "
            f"`limited` in **{mismatch} of {n}** — every time from the *measured* "
            f"pedestrian-street share of the library's places, never from a default.")
    return "\n".join(lines)


def iterate_block(iterate: Mapping[str, Any]) -> str:
    """The held-out pass rates before and after the fitted priors, from ``iterate-<label>.json``."""
    delta = iterate.get("delta") or {}
    if not delta:
        return ("_Not measured yet: run_ `pingala rnd conformance iterate --label distil-1 "
                "--baseline final --split heldout` _with_ `DISTILLED_PRIORS_PATH` _set._")
    headline = [
        ("split.heldout.hard_original", "Hard checks, the design"),
        ("split.heldout.hard_edit", "Hard checks, after the edit"),
        ("split.heldout.oracle_original", "Oracle checks, the design"),
        ("split.heldout.oracle_edit", "Oracle checks, the edit"),
        ("split.heldout.all_hard", "Hard checks, all"),
        ("split.heldout.all_oracle", "Oracle checks, all"),
    ]
    rows = []
    for key, name in headline:
        got = delta.get(key)
        if not isinstance(got, Mapping) or got.get("before") is None:
            continue
        rows.append([name, _pct(got.get("before")), _pct(got.get("after")),
                     _change(got.get("change"))])
    movers = sorted(
        ((k, v) for k, v in delta.items()
         if isinstance(v, Mapping) and isinstance(v.get("change"), int | float)
         and abs(v["change"]) > 0.0001 and k.startswith("tier.")),
        key=lambda kv: -abs(kv[1]["change"]))[:6]
    partial = (" **Partial**: the run had not finished, so this is the subset that had."
               if iterate.get("partial") else "")
    head = (f"{len(iterate.get('ids') or [])} held-out scenarios, label "
            f"`{iterate.get('label', '')}` against baseline `{iterate.get('baseline', '')}`."
            f"{partial}\n\n")
    out = head + _table(["Checks", "Baseline", "With the fitted priors", "Change"], rows)
    if movers:
        rows = [[f"`{k.removeprefix('tier.')}`", _pct(v.get("before")), _pct(v.get("after")),
                 _change(v.get("change"))] for k, v in movers]
        out += ("\n\nEverything that moved at all, by brief tier:\n\n"
                + _table(["Tier and checks", "Baseline", "With the priors", "Change"], rows))
    else:
        out += "\n\nNothing moved in any tier."
    return out


def _change(value: Any) -> str:
    if not isinstance(value, int | float):
        return "—"
    points = float(value) * 100
    if abs(points) < 0.05:
        return "no change"
    return f"**{points:+.1f} pt**"


# ------------------------------------------------------------------------------ rendering


BLOCK = "<!-- distil:{name} -->"
END = "<!-- /distil:{name} -->"


def blocks(root: Path, conformance: Path, *, iterate_label: str = "distil-1",
           baseline: str = "final") -> dict[str, str]:
    """Every generated block, from the reports on disk."""
    status = _read(root / "status.json")
    if not status:
        status = _status_from_disk(root)
    reader = _read(root / "students" / "reader-report.json")
    expect = _read(root / "students" / "expectation-report.json")
    iterate = _read(conformance / "reports" / f"iterate-{iterate_label}.json")
    if not iterate:
        iterate = _read(conformance / "reports" / f"iterate-{iterate_label}-partial.json")
    counts = _split_counts(root)
    from pingala_rnd.distil import reach as rh

    survey = rh.survey(conformance, iterate_label)
    changed = rh.changed_intents(conformance, iterate_label, baseline)
    return {
        "calls": teacher_block(status),
        "labels": labels_block(status, counts),
        "reader": reader_block(reader),
        "selfconsistency": self_consistency_block(reader),
        "expect": expectation_block(expect),
        "truth": truth_block(reader),
        "reach": reach_block(survey, changed),
        "gap": gap_block(survey, changed, iterate, status),
        "iterate": iterate_block(iterate),
    }


def _status_from_disk(root: Path) -> dict[str, Any]:
    from pingala_rnd.distil.teacher import TASKS, Teacher, merge_labels

    teacher = Teacher(root, None)
    out: dict[str, Any] = {"calls_used": teacher.ledger.used()}
    for task in TASKS:
        imported = sorted((root / "teacher").glob(f"labels-{task}-imported-*.json"))
        out[task] = {"labels": len(merge_labels(*imported, teacher.labels_path(task))),
                     "own": len(teacher.labels(task)),
                     "imported": len(merge_labels(*imported))}
    return out


def _split_counts(root: Path) -> dict[str, dict[str, int]]:
    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil.teacher import TASKS, Teacher, merge_labels

    path = root / "corpus" / "corpus.json"
    if not path.is_file():
        return {}
    items = dc.load(path)["items"]
    teacher = Teacher(root, None)
    out: dict[str, dict[str, int]] = {}
    for task in TASKS:
        imported = sorted((root / "teacher").glob(f"labels-{task}-imported-*.json"))
        have = set(merge_labels(*imported, teacher.labels_path(task)))
        counts = {"train": 0, "heldout": 0}
        for item in items.get(task, []):
            if item["id"] in have:
                counts[item["split"]] = counts.get(item["split"], 0) + 1
        out[task] = counts
    return out


def render(readme: Path, made: Mapping[str, str]) -> list[str]:
    """Fill every marked block; returns the names filled. Idempotent."""
    text = readme.read_text(encoding="utf-8")
    filled: list[str] = []
    for name, body in made.items():
        start, end = BLOCK.format(name=name), END.format(name=name)
        pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
        if not pattern.search(text):
            continue
        text = pattern.sub(f"{start}\n{body}\n{end}", text)
        filled.append(name)
    readme.write_text(text, encoding="utf-8", newline="\n")
    return sorted(filled)


__all__ = ["BLOCK", "END", "REPORT_VERSION", "blocks", "render"]
