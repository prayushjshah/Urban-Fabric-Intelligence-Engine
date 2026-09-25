"""``pingala rnd conformance ...``: the conformance harness from the command line.

    pingala rnd conformance build     # 500 scenarios + checks + edits + site summaries (JSON)
    pingala rnd conformance oracle    # Claude's expectations (batched CLI calls, cached, budget)
    pingala rnd conformance run       # scenario + edit through the software (3 workers, resumable)
    pingala rnd conformance compare   # hard + oracle checks -> report.json + baseline markdown
    pingala rnd conformance iterate   # re-run a subset after a fix and compare with the baseline
    pingala rnd conformance delta     # before/after of two runs that already exist

Defaults: ``--root D:/pingala-data/rnd/conformance-2026-09-22`` (outside the repo) and
``--source D:/pingala-data/rnd/data-era-2026-09-22`` (area bundles + R&D library built from the
read-only Data Hub copy; the live ``datahub.db`` is never opened).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

app = typer.Typer(help="Conformance harness: scenarios, checks, edits, Claude oracle, report.",
                  no_args_is_help=True)

DEFAULT_ROOT = Path("D:/pingala-data/rnd/conformance-2026-09-22")
DEFAULT_SOURCE = Path("D:/pingala-data/rnd/data-era-2026-09-22")

RootOpt = Annotated[Path, typer.Option(help="Conformance directory (outside the repo)")]
SourceOpt = Annotated[Path, typer.Option(help="R&D inputs: areas/ and library/")]


def _ws(root: Path, source: Path) -> Any:
    from pingala_rnd.conformance.runner import Workspace

    return Workspace(root, source)


def _select(scenarios: list[dict[str, Any]], split: str | None, ids: str | None,
            tier: str | None, edit: str | None, limit: int | None) -> list[str]:
    chosen = scenarios
    if ids:
        wanted = {x.strip() for x in ids.split(",") if x.strip()}
        chosen = [s for s in chosen if s["id"] in wanted]
    if split:
        chosen = [s for s in chosen if s["split"] == split]
    if tier:
        chosen = [s for s in chosen if s["tier"] == tier]
    if edit:
        chosen = [s for s in chosen if s["edit"]["type"] == edit]
    out = [s["id"] for s in chosen]
    return out[:limit] if limit else out


def _sample_per_edit(scenarios: list[dict[str, Any]], ids: list[str], per_edit: int) -> list[str]:
    """``per_edit`` scenarios per edit type (stable seeded order): the Claude edit-reader sample."""
    from pingala_rnd.conformance import MASTER_SEED
    from pingala_rnd.conformance.build import stable_seed

    by_id = {s["id"]: s for s in scenarios}
    taken: dict[str, int] = {}
    out = []
    for sid in sorted(ids, key=lambda x: stable_seed(MASTER_SEED, "claude-sample", x)):
        kind = by_id[sid]["edit"]["type"]
        if taken.get(kind, 0) < per_edit:
            taken[kind] = taken.get(kind, 0) + 1
            out.append(sid)
    return sorted(out)


@app.command()
def build(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    base: Annotated[Path | None, typer.Option(help="R&D scenarios.jsonl (the sites)")] = None,
    n: int = 500,
    summaries: Annotated[bool, typer.Option(help="Build the site summaries")] = True,
) -> None:
    """Generate the scenario set (deterministic) with checks, edits and site summaries."""
    from pingala_rnd import scenarios as rnd_scenarios
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.runner import _setup_env

    ws = _ws(root, source)
    _setup_env(ws)
    base_path = base or source / "scenarios" / "scenarios.jsonl"
    items = cb.generate(rnd_scenarios.load(base_path), n=n)
    if summaries:
        done = [0]

        def tick(_: str) -> None:
            done[0] += 1
            if done[0] % 50 == 0:
                typer.echo(f"  site summaries: {done[0]}/{len(items)}")

        cb.add_summaries(items, ws.areas, tick)
    digest = cb.save(items, ws.scenarios)
    typer.echo(f"{len(items)} scenarios -> {ws.scenarios} (sha256 {digest[:16]})")
    typer.echo(json.dumps(cb.describe(items), indent=1))


@app.command("build-extended")
def build_extended(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    base: Annotated[Path | None, typer.Option(help="R&D scenarios.jsonl (the first 500 sites)")]
    = None,
    n: Annotated[int, typer.Option(help="Total scenarios (the first 500 never move)")] = 10_000,
    sites_cache: Annotated[Path | None, typer.Option(
        help="Where the extra site cuts are kept (reused if present)")] = None,
    summaries: Annotated[bool, typer.Option(
        help="Build site summaries for the original 500 (the oracle's own subset is built by "
             "`distil`)")] = True,
    summaries_from: Annotated[Path | None, typer.Option(
        help="An existing conformance-scenarios.json whose site summaries are copied for the "
             "scenarios it shares (they are the same scenarios, so the summary still holds)")]
    = None,
) -> None:
    """Scale the scenario set to ``n``, keeping the 500 as an exact subset (docs/rnd)."""
    import json as _json

    from pingala_rnd import scenarios as rnd_scenarios
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance import extend as ce
    from pingala_rnd.conformance.runner import _setup_env

    ws = _ws(root, source)
    _setup_env(ws)
    base_path = base or source / "scenarios" / "scenarios.jsonl"
    base_sites = rnd_scenarios.load(base_path)
    extra_count = max(0, n - ce.BASE_COUNT)
    cache = sites_cache or root / "scenarios" / "extra-sites.json"
    extras: list[dict[str, Any]] = []
    if cache.is_file():
        extras = list(_json.loads(cache.read_text(encoding="utf-8"))["sites"])
        typer.echo(f"  reusing {len(extras)} cached site cuts from {cache}")
    if len(extras) < extra_count:
        typer.echo(f"  cutting {extra_count} extra sites from the area bundles...")
        areas = ce.load_areas(ws.areas)
        extras = ce.extra_sites(areas, extra_count,
                                progress=lambda k: typer.echo(f"    sites: {k}/{extra_count}"))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(_json.dumps({"count": len(extras), "sites": extras}, sort_keys=True),
                         encoding="utf-8")
    items = ce.generate_extended(base_sites, extras, n=n)
    if summaries_from is not None and summaries_from.is_file():
        # the same scenario (same site geometry and same brief) has the same summary
        known = {(s["id"], _json.dumps(s["site"]["geometry"], sort_keys=True),
                  s["brief"]["text"]): s["site_summary"]
                 for s in cb.load(summaries_from) if s.get("site_summary")}
        copied = 0
        for s in items:
            key = (s["id"], _json.dumps(s["site"]["geometry"], sort_keys=True),
                   s["brief"]["text"])
            if key in known:
                s["site_summary"] = known[key]
                copied += 1
        typer.echo(f"  copied {copied} site summaries from {summaries_from}")
    if summaries:
        wanted = set(ce.summary_ids(items))
        subset = [s for s in items if s["id"] in wanted]
        done = [0]

        def tick(_: str) -> None:
            done[0] += 1
            if done[0] % 50 == 0:
                typer.echo(f"  site summaries: {done[0]}/{len(subset)}")

        cb.add_summaries(subset, ws.areas, tick)
    digest = cb.save(items, ws.scenarios)
    typer.echo(f"{len(items)} scenarios -> {ws.scenarios} (sha256 {digest[:16]})")
    typer.echo(json.dumps(ce.describe_extended(items), indent=1))


@app.command()
def distil(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    answers_from: Annotated[Path | None, typer.Option(
        help="An oracle directory whose cached answers are reused (copied in if missing)")] = None,
    max_calls: Annotated[int, typer.Option(
        help="Oracle calls the uncovered shapes may cost (10 scenarios a call)")] = 40,
    summaries: Annotated[bool, typer.Option(
        help="Build the site summaries the picked scenarios need before they can be asked")]
    = True,
) -> None:
    """Distil the cached oracle answers into deterministic expectation rules, and pick the few
    scenario shapes the cache cannot cover at all (at most ``max_calls`` calls' worth)."""
    import shutil

    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance import distil as cd
    from pingala_rnd.conformance.runner import _setup_env

    ws = _ws(root, source)
    _setup_env(ws)
    ws.oracle.mkdir(parents=True, exist_ok=True)
    if answers_from is not None and answers_from.is_dir():
        for path in sorted(answers_from.glob("answers-*.json")):
            target = ws.oracle / path.name
            if not target.is_file():
                shutil.copy2(path, target)
                typer.echo(f"  copied {path.name} from {answers_from}")
    scenarios = cb.load(ws.scenarios)
    answers = cd.load_answers(ws.oracle)
    if not answers:
        raise typer.BadParameter(f"no cached oracle answers under {ws.oracle}")
    distilled = cd.distil(scenarios, answers)
    digest = cd.save(distilled, ws.oracle / f"distilled-{cd.DISTIL_VERSION.split('/')[-1]}.json")
    cover = cd.coverage(scenarios, answers, distilled)
    gaps = cd.uncovered_shapes(scenarios, answers, distilled)
    thin = cd.thin_shapes(scenarios, answers, distilled)
    picked = cd.pick_for_oracle(scenarios, answers, distilled, max_calls=max_calls)
    (ws.oracle / "oracle-todo.json").write_text(
        json.dumps({"max_calls": max_calls, "scenarios": picked,
                    "uncovered_shapes": gaps[:40], "thin_shapes": thin[:60]}, indent=1),
        encoding="utf-8",
    )
    if summaries and picked:
        wanted = set(picked)
        subset = [s for s in scenarios if s["id"] in wanted and not s.get("site_summary")]
        if subset:
            typer.echo(f"  building {len(subset)} site summaries for the picked scenarios...")
            cb.add_summaries(subset, ws.areas)
            cb.save(scenarios, ws.scenarios)
    typer.echo(json.dumps({
        "distilled": str((ws.oracle / f"distilled-{cd.DISTIL_VERSION.split('/')[-1]}.json")
                         .as_posix()),
        "sha256": digest[:16],
        "rules": len(distilled["rules"]),
        "edit_rules": len(distilled["edit_rules"]),
        "coverage": cover,
        "uncovered_shapes": len(gaps),
        "thin_shapes": len(thin),
        "thin_scenarios": sum(int(g["scenarios"]) for g in thin),
        "picked_for_oracle": len(picked),
        "oracle_calls_needed": -(-len(picked) // 10),
    }, indent=1))


@app.command()
def oracle(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    max_calls: Annotated[int | None, typer.Option(help="CLI calls in this invocation")] = None,
    budget: Annotated[int, typer.Option(help="Total CLI calls allowed (ledger)")] = 120,
    env_file: Annotated[Path | None, typer.Option(help="The app's .env (located if empty)")] = None,
    split: str | None = None,
    ids: str | None = None,
    ids_file: Annotated[Path | None, typer.Option(
        help="A JSON list of scenario ids (e.g. oracle/oracle-todo.json)")] = None,
    limit: int | None = None,
) -> None:
    """Ask Claude (local Claude Code CLI) for its expectations, 10 scenarios per call, cached."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.oracle import Oracle, cli_transport

    ws = _ws(root, source)
    scenarios = cb.load(ws.scenarios)
    if ids_file is not None and ids_file.is_file():
        document = json.loads(ids_file.read_text(encoding="utf-8"))
        listed = document if isinstance(document, list) else document.get("scenarios") or []
        ids = ",".join(str(x) for x in listed)
    wanted = set(_select(scenarios, split, ids, None, None, limit))
    transport, model_id = cli_transport(env_file, ws.oracle / "cli-cache")
    status = Oracle(root, transport, model_id, budget).run(
        [s for s in scenarios if s["id"] in wanted], max_calls=max_calls, log=typer.echo)
    typer.echo(json.dumps(status, indent=1))


@app.command()
def run(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: Annotated[str, typer.Option(help="Run label (results under runs/<label>)")] = "baseline",
    workers: Annotated[int, typer.Option(help="Worker processes (1-3)")] = 3,
    edit_reader: Annotated[str, typer.Option(help="rules | claude")] = "rules",
    budget: Annotated[int, typer.Option(help="Total CLI calls allowed (ledger)")] = 120,
    env_file: Path | None = None,
    options: Annotated[int, typer.Option(help="Options per study")] = 8,
    split: str | None = None,
    ids: str | None = None,
    tier: str | None = None,
    edit: str | None = None,
    limit: int | None = None,
    batch: Annotated[int, typer.Option(help="Scenarios per worker process")] = 25,
    keep_variants: bool = True,
    per_edit: Annotated[int | None, typer.Option(
        help="Stratified sample: this many scenarios per edit type")] = None,
) -> None:
    """Run scenarios + edits through the software (resumable; crashed chunks rerun once)."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.runner import run_label

    ws = _ws(root, source)
    scenarios = cb.load(ws.scenarios)
    chosen = _select(scenarios, split, ids, tier, edit, None if per_edit else limit)
    if per_edit:
        chosen = _sample_per_edit(scenarios, chosen, per_edit)[:limit]
    counts = run_label(ws, label, chosen, workers=workers, edit_reader=edit_reader,
                       env_file=env_file, max_calls=budget, n_options=options,
                       keep_variants=keep_variants, batch=batch)
    typer.echo(json.dumps({"label": label, "scenarios": len(chosen), "counts": counts}))


@app.command()
def compare(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: str = "baseline",
    run_set: Annotated[str | None, typer.Option(
        "--set", help="Report against a frozen run set, e.g. core-1500, so the coverage is a share "
                      "of the scenarios actually being run")] = None,
    claude_label: Annotated[str | None, typer.Option(
        help="Run label of the Claude edit-reader sample")] = "claude-edit",
    out: Annotated[Path | None, typer.Option(help="report.json path")] = None,
    markdown: Annotated[Path | None, typer.Option(help="Also write the baseline markdown")] = None,
    full_markdown: Annotated[Path | None, typer.Option(
        help="Write the whole report document (coverage, crashes, tables, clusters)")] = None,
    title: Annotated[str, typer.Option(help="Title of the full report document")]
    = "Conformance baseline",
    intro_file: Annotated[Path | None, typer.Option(
        help="Markdown read in under the title, so the prose survives a regeneration")] = None,
    notes_file: Annotated[Path | None, typer.Option(
        help="Markdown appended as the document's Notes section")] = None,
) -> None:
    """Evaluate hard + oracle checks; write report.json (and the baseline markdown)."""
    from pingala_rnd.conformance.report import build_report, write_full_markdown, write_markdown

    ws = _ws(root, source)
    ids = None
    if run_set:
        from pingala_rnd.lab import runsets as rs

        frozen = rs.load(rs.path_for(root, run_set))
        ids = [str(i) for i in frozen["scenario_ids"]]
        typer.echo(f"run set {run_set}: {len(ids)} scenarios, hash {frozen['hash'][:16]}")
    report = build_report(ws, label, ids=ids, claude_label=claude_label)
    if run_set:
        report["run_set"] = {"name": run_set, "scenarios": len(ids or [])}
    path = out or root / "report.json"
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str),
                    encoding="utf-8")
    typer.echo(f"report -> {path}")
    typer.echo(json.dumps(report["summary"], indent=1))
    if markdown is not None:
        write_markdown(report, markdown)
        typer.echo(f"markdown -> {markdown}")
    if full_markdown is not None:
        def _lines(path: Path | None) -> list[str]:
            return path.read_text(encoding="utf-8").splitlines() if path and path.is_file() else []

        write_full_markdown(report, full_markdown, title=title, intro=_lines(intro_file),
                            notes=_lines(notes_file))
        typer.echo(f"report document -> {full_markdown}")


@app.command("delta")
def delta_labels(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    old: Annotated[str, typer.Option(help="The label of the earlier run")] = "baseline-10k",
    new: Annotated[str, typer.Option(help="The label of the later run")] = "after-10k",
    run_set: Annotated[str | None, typer.Option(
        "--set", help="Compare only this frozen run set, e.g. core-1500")] = None,
    out: Annotated[Path | None, typer.Option(help="Write the delta JSON here")] = None,
) -> None:
    """Before/after of two runs that already exist, on the scenarios they share.

    Nothing is re-run. Only scenarios both labels finished are compared, so a partial run on either
    side cannot flatter the other."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.report import build_report, delta, load_runs

    ws = _ws(root, source)
    scenarios = cb.load(ws.scenarios)
    wanted = {s["id"] for s in scenarios}
    if run_set:
        from pingala_rnd.lab import runsets as rs

        wanted &= set(rs.load(rs.path_for(root, run_set))["scenario_ids"])
    by_id = {s["id"]: s for s in scenarios if s["id"] in wanted}
    done_old = {sid for sid, run in load_runs(ws, old, by_id).items()
                if run.get("status") == "done"}
    done_new = {sid for sid, run in load_runs(ws, new, by_id).items()
                if run.get("status") == "done"}
    shared = sorted(done_old & done_new)
    if not shared:
        raise typer.BadParameter(f"no scenario is finished under both {old!r} and {new!r}")
    before = build_report(ws, old, ids=shared, claude_label=None, write_rows=False)
    after = build_report(ws, new, ids=shared, claude_label=None, write_rows=False)
    result = {
        "old": old,
        "new": new,
        "run_set": run_set,
        "compared": len(shared),
        "finished_old_only": len(done_old - done_new),
        "finished_new_only": len(done_new - done_old),
        "delta": delta(before, after),
        "before": before["summary"],
        "after": after["summary"],
    }
    path = out or ws.reports / f"delta-{old}-vs-{new}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    typer.echo(f"delta -> {path}")
    typer.echo(json.dumps({"compared": result["compared"], "delta": result["delta"]}, indent=1))


@app.command()
def iterate(
    root: RootOpt = DEFAULT_ROOT,
    source: SourceOpt = DEFAULT_SOURCE,
    label: Annotated[str, typer.Option(help="New run label, e.g. fix-fsi-1")] = "iterate",
    baseline: Annotated[str, typer.Option(help="Label to compare against")] = "baseline",
    cluster: Annotated[str | None, typer.Option(
        help="Re-run only scenarios in this mismatch cluster (from report.json)")] = None,
    split: Annotated[str | None, typer.Option(help="heldout (default) | train | all")] = "heldout",
    ids: str | None = None,
    tier: str | None = None,
    edit: str | None = None,
    limit: Annotated[int | None, typer.Option(help="At most N scenarios")] = 60,
    workers: int = 3,
    options: int = 8,
) -> None:
    """Re-run a subset quickly after a fix and show pass-rate deltas against the baseline."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.report import build_report, delta
    from pingala_rnd.conformance.runner import run_label

    ws = _ws(root, source)
    scenarios = cb.load(ws.scenarios)
    if cluster:
        base_report = json.loads((root / "report.json").read_text("utf-8"))
        members = next((c["scenarios"] for c in base_report["clusters"] if c["key"] == cluster),
                       None)
        if members is None:
            raise typer.BadParameter(f"no cluster {cluster!r} in report.json")
        ids = ",".join(members)
    chosen = _select(scenarios, None if split == "all" else split, ids, tier, edit, limit)
    counts = run_label(ws, label, chosen, workers=workers, n_options=options)
    typer.echo(json.dumps({"label": label, "scenarios": len(chosen), "counts": counts}))
    new = build_report(ws, label, ids=chosen, claude_label=None)
    old = build_report(ws, baseline, ids=chosen, claude_label=None)
    result = delta(old, new)
    (ws.reports).mkdir(parents=True, exist_ok=True)
    (ws.reports / f"iterate-{label}.json").write_text(json.dumps(
        {"label": label, "baseline": baseline, "ids": chosen, "delta": result}, indent=1),
        encoding="utf-8")
    typer.echo(json.dumps(result, indent=1))


__all__ = ["app"]
