"""``pingala rnd distil ...``: the distillation pipeline from the command line.

    pingala rnd distil corpus          # the deterministic label corpus (JSON, outside the repo)
    pingala rnd distil import-oracle   # the conformance oracle's 500 answers as free labels
    pingala rnd distil teach reading   # the teacher pass (batched, cached, budgeted, resumable)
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
) -> None:
    """Train student 2 (the expectation model) on the teacher's labels, training split only."""
    from pingala_rnd.distil import corpus as dc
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
    report = {"labels": len(labels), "table_rows": len(table.ids), "model": str(out),
              "sha256": digest, "training": info,
              "heldout": ex.score(model, table, "heldout"),
              "train": ex.score(model, table, "train")}
    (root / "students" / "expectation-report.json").write_text(
        json.dumps(report, indent=1), encoding="utf-8")
    typer.echo(json.dumps(report, indent=1))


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
