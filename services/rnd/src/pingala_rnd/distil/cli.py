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
    from pingala_rnd.distil.teacher import TASKS, Teacher, cli_transport

    if task not in TASKS:
        raise typer.BadParameter(f"task must be one of {', '.join(TASKS)}")
    from pingala_rnd.distil.teacher import merge_labels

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
