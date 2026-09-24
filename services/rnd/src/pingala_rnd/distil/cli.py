"""``pingala rnd distil ...``: the distillation pipeline from the command line.

    pingala rnd distil corpus          # the deterministic label corpus (JSON, outside the repo)
    pingala rnd distil import-oracle   # the conformance oracle's 500 answers as free labels
    pingala rnd distil teach reading   # the teacher pass (batched, cached, budgeted, resumable)
    pingala rnd distil train-reader    # student 1: the brief reader, then the held-out tables
    pingala rnd distil train-expect    # student 2: the expectation model, then the held-out error
    pingala rnd distil fit             # fit the engine's own free parameters (training split)
    pingala rnd distil report          # fill the evidence tables from the measured JSON
    pingala rnd distil status          # calls used, labels held, where a run stopped

Defaults: ``--root D:/pingala-data/distil-2026-09-25`` (outside the repo) and
``--conformance D:/pingala-data/rnd/conformance-2026-09-22`` (the 500 scenarios and their site
summaries, reused so no site pipeline has to run again).
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Annotated, Any

import typer

app = typer.Typer(help="Distillation: teacher labels, student models, parameter fitting.",
                  no_args_is_help=True)

DEFAULT_ROOT = Path("D:/pingala-data/distil-2026-09-25")
DEFAULT_CONFORMANCE = Path("D:/pingala-data/rnd/conformance-2026-09-22")

RootOpt = Annotated[Path, typer.Option(help="Distillation directory (outside the repo)")]
ConfOpt = Annotated[Path, typer.Option(help="Conformance directory (scenarios, oracle answers)")]


def _corpus_path(root: Path) -> Path:
    return root / "corpus" / "corpus.json"


@app.command()
def corpus(
    root: RootOpt = DEFAULT_ROOT,
    conformance: ConfOpt = DEFAULT_CONFORMANCE,
    reading: Annotated[int, typer.Option(help="Brief-only items for the reader student")] = 2000,
    expectation: Annotated[int, typer.Option(help="Extra brief x site pairings")] = 2000,
    paraphrase: Annotated[int, typer.Option(help="Briefs to paraphrase (10 each)")] = 100,
) -> None:
    """Build the label corpus (deterministic; the conformance held-out split is inherited)."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.distil import corpus as dc

    scenarios = cb.load(conformance / "scenarios" / "conformance-scenarios.json")
    built = dc.build(scenarios, reading=reading, expectation=expectation, paraphrase=paraphrase)
    digest = dc.save(built, _corpus_path(root))
    typer.echo(f"corpus -> {_corpus_path(root)} (sha256 {digest[:16]})")
    typer.echo(json.dumps(dc.describe(built), indent=1))


@app.command("import-oracle")
def import_oracle(
    root: RootOpt = DEFAULT_ROOT,
    conformance: ConfOpt = DEFAULT_CONFORMANCE,
    digest: Annotated[str, typer.Option(help="Oracle prompt digest to import")] = "cc7738ba8b5b",
) -> None:
    """Turn the conformance oracle's cached answers into expectation labels (costs 0 calls)."""
    from pingala_rnd.distil.teacher import import_oracle_answers

    src = conformance / "oracle" / f"answers-{digest}.json"
    if not src.is_file():
        raise typer.BadParameter(f"no oracle answers at {src}")
    out = root / "teacher" / f"labels-expectation-imported-{digest}.json"
    typer.echo(json.dumps(import_oracle_answers(src, out), indent=1))


@app.command()
def teach(
    task: Annotated[str, typer.Argument(help="reading | expectation | paraphrase")],
    root: RootOpt = DEFAULT_ROOT,
    budget: Annotated[int, typer.Option(help="Total CLI calls allowed (one ledger)")] = 300,
    max_calls: Annotated[int | None, typer.Option(help="Calls in this invocation")] = None,
    workers: Annotated[int, typer.Option(help="Batches in flight at once (1-3)")] = 2,
    split: Annotated[str | None, typer.Option(help="Label only this split")] = None,
    limit: Annotated[int | None, typer.Option(help="Label at most this many items")] = None,
    env_file: Annotated[Path | None, typer.Option(help="The app's .env (located if empty)")] = None,
) -> None:
    """Ask the teacher for a task's labels: 20 items per call, cached on disk, resumable."""
    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil.teacher import TASKS, Teacher, cli_transport, merge_labels

    if task not in TASKS:
        raise typer.BadParameter(f"task must be one of {', '.join(TASKS)}")
    items = list(dc.load(_corpus_path(root))["items"][task])
    # labels imported free (the conformance oracle's cached answers) are never asked again
    have = set(merge_labels(*sorted((root / "teacher").glob(f"labels-{task}-imported-*.json"))))
    items = [i for i in items if i["id"] not in have]
    if split:
        items = [i for i in items if i["split"] == split]
    if limit:
        items = items[:limit]
    transport, model_id = cli_transport(env_file, root / "teacher" / "cli-cache")
    status = Teacher(root, transport, model_id, budget).run(
        task, items, max_calls=max_calls, workers=max(1, min(3, workers)),
        log=lambda line: typer.echo("  " + line))
    typer.echo(json.dumps(status, indent=1))


def _rules_reader() -> Any:
    """The deterministic rule reader as a ``text -> signals dict`` function, memoised.

    Student 2's features come from this reader, not from the teacher and not from the grammar's
    ground truth: it is what the engine has for certain at prediction time.
    """
    from pingala_intent.signals import read_brief_rules

    @functools.cache
    def read(text: str) -> Any:
        return read_brief_rules(text).model_dump(mode="json", exclude_none=True)

    return read


def _expectation_labels(root: Path) -> dict[str, Any]:
    from pingala_rnd.distil.teacher import Teacher, merge_labels

    imported = sorted((root / "teacher").glob("labels-expectation-imported-*.json"))
    return merge_labels(*imported, Teacher(root, None).labels_path("expectation"))


@app.command("train-expect")
def train_expect(
    root: RootOpt = DEFAULT_ROOT,
    rounds: Annotated[int, typer.Option(help="Boosting rounds (a tuning slice picks the count)")]
    = 150,
    rate: Annotated[float, typer.Option(help="Learning rate")] = 0.08,
    depth: Annotated[int, typer.Option(help="Tree depth")] = 3,
    min_leaf: Annotated[int, typer.Option(help="Smallest leaf")] = 8,
    experiments: Annotated[Path, typer.Option(help="Shared experiment records (engine baseline)")]
    = Path("D:/pingala-data/experiments"),
    run_group: Annotated[str, typer.Option(help="Run group the engine baseline comes from")]
    = "conformance-final",
) -> None:
    """Train student 2 (the expectation model) on the teacher's labels, training split only."""
    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil import delivered as dl
    from pingala_rnd.distil import expectation as ex

    labels = _expectation_labels(root)
    if not labels:
        raise typer.BadParameter("no expectation labels yet: run import-oracle and/or teach")
    items = dc.load(_corpus_path(root))["items"]["expectation"]
    table = ex.build_table(items, labels, _rules_reader())
    teachers = {str(r.get("teacher_model") or "") for r in labels.values()}
    prompts = {str(r.get("teacher_prompt") or "") for r in labels.values()}
    model, info = ex.train(table, teacher_model="+".join(sorted(t for t in teachers if t)),
                           teacher_prompt="+".join(sorted(p for p in prompts if p)),
                           rounds=rounds, rate=rate, max_depth=depth, min_leaf=min_leaf)
    out = root / "students" / "expectation.json"
    digest = ex.save(model, out)
    # the engine's own delivered numbers, from the shared experiment records: the baseline that
    # matters, because it is the thing a prior would replace
    engine = dl.for_corpus(items, dl.load(experiments, run_group=run_group))
    report = {"labels": len(labels), "table_rows": len(table.ids), "model": str(out),
              "sha256": digest, "training": info,
              "engine_baseline": {"rows": len(engine), "run_group": run_group,
                                  "from": str(experiments)},
              "heldout": ex.score(model, table, "heldout", engine),
              "train": ex.score(model, table, "train", engine)}
    (root / "students" / "expectation-report.json").write_text(
        json.dumps(report, indent=1), encoding="utf-8")
    typer.echo(json.dumps(report, indent=1))


@app.command("train-reader")
def train_reader(
    root: RootOpt = DEFAULT_ROOT,
    rounds: Annotated[int, typer.Option(help="Boosting rounds per head")] = 80,
    rate: Annotated[float, typer.Option(help="Learning rate")] = 0.2,
    depth: Annotated[int, typer.Option(help="Tree depth")] = 3,
    min_leaf: Annotated[int, typer.Option(help="Smallest leaf")] = 4,
) -> None:
    """Train student 1 (the brief reader) on the teacher's readings, training split only.

    Then measure it on the held-out split against the rule reader (exact match per measurable
    attribute), against the brief grammar's **ground truth** (which is what keeps the teacher
    honest), and for self-consistency across the teacher's paraphrases.
    """
    from pingala_intent.distilled.reader import load as load_reader
    from pingala_intent.distilled_llm import STATED_NUMBERS
    from pingala_intent.signals import read_brief_rules

    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil import reader as rd
    from pingala_rnd.distil.teacher import Teacher, merge_labels, spec

    teacher = Teacher(root, None)
    labels = merge_labels(teacher.labels_path("reading"))
    if not labels:
        raise typer.BadParameter("no reading labels yet: run `teach reading`")
    items = dc.load(_corpus_path(root))["items"]["reading"]
    teachers = {str(r.get("teacher_model") or "") for r in labels.values()}
    model, info = rd.train(items, labels, rounds=rounds, rate=rate, max_depth=depth,
                           min_leaf=min_leaf,
                           teacher_model="+".join(sorted(t for t in teachers if t)),
                           teacher_prompt=spec("reading").prompt_digest())
    out = root / "students" / "reader.json"
    digest = rd.save(model, out)
    student = load_reader(out)  # measured through the product's own loader, not the fitted object

    def read_student(text: str) -> dict[str, Any]:
        return student.read(text)[0].model_dump(mode="json", exclude_none=True)

    def read_rules(text: str) -> dict[str, Any]:
        return read_brief_rules(text).model_dump(mode="json", exclude_none=True)

    def read_shipped(text: str) -> dict[str, Any]:
        """What the product actually answers: the student, with the stated numbers taken from the
        rule reader (``distilled_numbers_from_rules``, the guardrail applied to the reader)."""
        signals, _ = student.read(text)
        rules = read_brief_rules(text)
        changed = {name: got for name in STATED_NUMBERS
                   if (got := getattr(rules, name, None)) is not None}
        body = signals.model_copy(update=changed) if changed else signals
        return body.model_dump(mode="json", exclude_none=True)

    readers = {"student": read_student, "shipped": read_shipped, "rules": read_rules}
    report: dict[str, Any] = {
        "labels": len(labels), "model": str(out), "sha256": digest,
        "model_id": f"local:distilled-reader-{student.digest()}", "training": info,
        "heldout": rd.compare(readers, items, labels, split="heldout"),
        "train": rd.compare(readers, items, labels, split="train"),
    }
    held = [i for i in items if i["split"] == "heldout" and i["id"] in labels]
    report["teacher_vs_ground_truth"] = rd.against_truth(
        held, {i["id"]: labels[i["id"]]["signals"] for i in held})
    report["student_vs_ground_truth"] = rd.against_truth(
        held, {i["id"]: read_student(str(i["brief"]["text"])) for i in held})
    report["rules_vs_ground_truth"] = rd.against_truth(
        held, {i["id"]: read_rules(str(i["brief"]["text"])) for i in held})
    report["shipped_vs_ground_truth"] = rd.against_truth(
        held, {i["id"]: read_shipped(str(i["brief"]["text"])) for i in held})
    paraphrases = _paraphrase_groups(root)
    if paraphrases:
        report["self_consistency"] = {
            name: rd.self_consistency(read, paraphrases) for name, read in readers.items()}
    (root / "students" / "reader-report.json").write_text(
        json.dumps(report, indent=1), encoding="utf-8")
    typer.echo(json.dumps({k: v for k, v in report.items() if k != "training"}, indent=1))


def _paraphrase_groups(root: Path) -> dict[str, list[str]]:
    """``{brief text: [paraphrase, ...]}`` from the teacher's paraphrase labels."""
    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil.teacher import Teacher, merge_labels

    labels = merge_labels(Teacher(root, None).labels_path("paraphrase"))
    if not labels:
        return {}
    items = dc.load(_corpus_path(root))["items"]["paraphrase"]
    out: dict[str, list[str]] = {}
    for item in items:
        got = labels.get(item["id"])
        if got and got.get("paraphrases"):
            out[str(item["brief"]["text"])] = [str(p) for p in got["paraphrases"]]
    return out


@app.command("fit")
def fit_parameters(
    root: RootOpt = DEFAULT_ROOT,
    out: Annotated[Path | None, typer.Option(help="Priors file (default <root>/priors.json)")]
    = None,
    min_rows: Annotated[int, typer.Option(help="Fewest labelled rows a prior needs")] = 40,
) -> None:
    """Fit the engine's own free parameters to the teacher's expectations, training split only.

    Writes the distilled priors and a report of every fit: what the engine used, what the rule
    produced, how many labelled rows were behind it, and what the rule was. Measure the effect with
    `pingala rnd conformance iterate --label distil-<n> --baseline final --split heldout` and
    `DISTILLED_PRIORS_PATH` pointing at the file.
    """
    from pingala_rnd.distil import corpus as dc
    from pingala_rnd.distil import fit as ft

    labels = _expectation_labels(root)
    if not labels:
        raise typer.BadParameter("no expectation labels yet: run import-oracle and/or teach")
    items = dc.load(_corpus_path(root))["items"]["expectation"]
    teachers = {str(r.get("teacher_model") or "") for r in labels.values()}
    prompts = {str(r.get("teacher_prompt") or "") for r in labels.values()}
    priors, report = ft.fit(items, labels, min_rows=min_rows,
                            teacher_model="+".join(sorted(t for t in teachers if t)),
                            teacher_prompt="+".join(sorted(p for p in prompts if p)))
    path = out or root / "priors.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(priors.to_json(), indent=1), encoding="utf-8")
    (root / "priors-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    typer.echo(f"priors -> {path}")
    typer.echo(json.dumps(report, indent=1))


@app.command("report")
def write_report(
    root: RootOpt = DEFAULT_ROOT,
    conformance: ConfOpt = DEFAULT_CONFORMANCE,
    readme: Annotated[Path | None, typer.Option(help="The evidence doc to fill")] = None,
    iterate_label: Annotated[str, typer.Option(help="Conformance iterate label to report")]
    = "distil-1",
) -> None:
    """Fill the evidence tables in docs/research/distillation/README.md from the measured JSON.

    Only the marked blocks change, so a number in the doc is always the number in the report and a
    transcription error cannot survive a rerun.
    """
    from pingala_rnd.conformance.build import repo_root
    from pingala_rnd.distil import report as dr

    path = readme or repo_root() / "docs" / "research" / "distillation" / "README.md"
    if not path.is_file():
        raise typer.BadParameter(f"no evidence doc at {path}")
    made = dr.blocks(root, conformance, iterate_label=iterate_label)
    filled = dr.render(path, made)
    typer.echo(f"{path} <- {len(filled)} blocks: {', '.join(filled)}")
    missing = sorted(set(made) - set(filled))
    if missing:
        typer.echo(f"  no marker in the doc for: {', '.join(missing)}")


@app.command()
def status(root: RootOpt = DEFAULT_ROOT) -> None:
    """Calls used against the budget, labels held per task, and where a run last stopped."""
    from pingala_rnd.distil.teacher import TASKS, Teacher, merge_labels

    teacher = Teacher(root, None)
    out: dict[str, Any] = {"root": str(root), "calls_used": teacher.ledger.used()}
    for task in TASKS:
        imported = sorted((root / "teacher").glob(f"labels-{task}-imported-*.json"))
        own = teacher.labels_path(task)
        out[task] = {
            "labels": len(merge_labels(*imported, own)),
            "own": len(teacher.labels(task)),
            "imported": len(merge_labels(*imported)),
            "prompt": own.name,
        }
        state = root / "teacher" / f"status-{task}.json"
        if state.is_file():
            got = json.loads(state.read_text("utf-8"))
            out[task]["stopped"] = got.get("stopped")
            out[task]["stopped_at"] = got.get("stopped_at")
    typer.echo(json.dumps(out, indent=1))


__all__ = ["app"]
