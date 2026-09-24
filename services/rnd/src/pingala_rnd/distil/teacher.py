"""The teacher pass: a frontier model labels the corpus at scale, batched, cached and budgeted.

Called through the local Claude Code CLI exactly as the product's brief reader calls it
(:mod:`pingala_intent.claude_code_llm`: print mode, one turn, no tools, MCP, skills or
customisations, a replaced system prompt, an empty working directory, an allow-listed environment).
The transport is shared with the conformance oracle, so there is one way to reach the model.

Three tasks, each with its own pinned prompt version (a changed prompt is a new version, hence a
new cache, so reruns of one version stay comparable):

``reading``
    :data:`READING_VERSION`. Brief text only -> the UPS ``BriefSignals`` fields. The answer is
    validated against the real generated model, so a label is either a valid ``BriefSignals`` or it
    is not a label.

``expectation``
    :data:`EXPECTATION_VERSION`. Brief + numeric site summary -> the expected form (FSI, height
    range, block size and aspect, typology mix, street pattern, open-space share, pedestrian share,
    car access), each with one line of rationale.

``paraphrase``
    :data:`PARAPHRASE_VERSION`. Brief text only -> ten paraphrases that keep every stated number and
    every named place, for the student's self-consistency measurement.

**Budget.** :data:`~pingala_rnd.distil.DEFAULT_TEACHER_BUDGET` real calls across all three tasks,
counted in one ledger (cache hits are free). When a limit is hit the loop stops cleanly and records
where, in ``status-<task>.json``.

**What is sent, and nothing else**: the task's fixed system prompt, the answer schema, and per item a
batch-local key (``s1`` ... ``s20``: not a corpus id), the synthetic brief text and, for
``expectation``, the numeric site summary. No ids, files, geometry, client documents or code clause
text.

Tests use a fake transport; nothing here calls a real model on its own.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from pingala_rnd.conformance.oracle import (
    CarAnswer,
    Ledger,
    PatternAnswer,
    Range,
    Transport,
    TypologyAnswer,
)
from pingala_rnd.distil import (
    DEFAULT_TEACHER_BUDGET,
    PARAPHRASE_BATCH,
    TEACHER_BATCH,
)

Task = Literal["reading", "expectation", "paraphrase"]
TASKS: tuple[Task, ...] = ("reading", "expectation", "paraphrase")

READING_VERSION = "distil-reading/1.0.0"
EXPECTATION_VERSION = "distil-expectation/1.0.0"
PARAPHRASE_VERSION = "distil-paraphrase/1.0.0"
TEACHER_TIMEOUT_S = 600.0
PARAPHRASES = 10


# ------------------------------------------------------------------------------ answer schemas


def _brief_signals_fields() -> frozenset[str]:
    from pingala_schema.models import BriefSignals

    return frozenset(BriefSignals.model_fields)


class ReadingAnswer(BaseModel):
    """One brief read by the teacher. ``signals`` is validated against the generated UPS
    ``BriefSignals`` (unknown properties are dropped first, so one stray key does not throw away
    the whole reading)."""

    model_config = ConfigDict(extra="ignore")

    key: str
    signals: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_signals(self) -> ReadingAnswer:
        from pingala_schema.models import BriefSignals

        kept = {k: v for k, v in self.signals.items() if k in _brief_signals_fields()}
        self.signals = BriefSignals.model_validate(kept).model_dump(
            mode="json", exclude_none=True
        )
        return self


class ReadingBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    readings: list[ReadingAnswer]


class ExpectationAnswer(BaseModel):
    """The expected form for one brief on one site: what a competent designer would deliver."""

    model_config = ConfigDict(extra="ignore")

    key: str
    fsi: Range
    height_max_m: Range
    block_area_m2: Range
    block_aspect: Range
    open_share: Range
    pedestrian_share: Range
    typology: TypologyAnswer
    typology_mix: dict[str, float] = Field(default_factory=dict)
    street_pattern: PatternAnswer
    car_access: CarAnswer
    unmeasured: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _tidy(self) -> ExpectationAnswer:
        for name in ("open_share", "pedestrian_share"):
            r = getattr(self, name)
            if 1.0 < r.hi <= 100.0:  # answered in percent
                r.expected, r.lo, r.hi = r.expected / 100, r.lo / 100, r.hi / 100
            if r.hi > 1.0:
                raise ValueError(f"{name} is a share 0-1")
        mix = {k: float(v) for k, v in self.typology_mix.items() if k in _TYPOLOGIES}
        total = sum(mix.values())
        if total > 1.5:  # answered in percent
            mix, total = {k: v / 100 for k, v in mix.items()}, total / 100
        self.typology_mix = {k: round(v / total, 4) for k, v in mix.items()} if total > 0 else {}
        if self.block_aspect.lo < 1.0:  # an aspect is the long side over the short side
            self.block_aspect.lo = 1.0
            self.block_aspect.expected = max(1.0, self.block_aspect.expected)
            self.block_aspect.hi = max(1.0, self.block_aspect.hi)
        return self


class ExpectationBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    expectations: list[ExpectationAnswer]


class ParaphraseAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    paraphrases: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _tidy(self) -> ParaphraseAnswer:
        seen: list[str] = []
        for p in self.paraphrases:
            text = " ".join(str(p).split())
            if text and text not in seen:
                seen.append(text)
        self.paraphrases = seen[:PARAPHRASES]
        return self


class ParaphraseBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    paraphrases: list[ParaphraseAnswer]


_TYPOLOGIES = frozenset(TypologyAnswer.model_fields["primary"].annotation.__args__)  # type: ignore[union-attr]


# ------------------------------------------------------------------------------ prompts

READING_SYSTEM_PROMPT = """You are an experienced urban designer reading design briefs for a \
generative urban design tool. For each brief, return the structured reading: only what the brief \
states or clearly implies, and nothing you merely assume. This is a reading, not a design: do not \
invent numbers the brief does not give.

Rules:
- Leave out every property the brief does not state or clearly imply. An empty or site-only brief \
reads as an (almost) empty object; that is the right answer, not a failure.
- Numbers: put an FSI/FAR the brief states in "fsi_target". Amounts that fix how much is built \
(homes, dwellings per hectare, population, persons per hectare, built-up area, revenue) go in \
"quantities", never converted to FSI. A height in metres goes in "height_max_m"; a height in \
storeys goes in "storeys_max"; give both only if the brief gives both. An open-space share goes in \
"open_space_share" as a fraction 0-1, and only when it is a minimum the design must reach.
- Named places the brief asks to emulate go in "precedent_places" by their plain name (e.g. \
"Barcelona Eixample", "Paris Haussmann"). Character words go in "style_keywords" as written.
- Feel words (cozy, luxurious, walkable, green, dense, quiet, lively, airy) go in "feel" as the \
measurable dimension each implies and the direction it moves. Say only WHICH dimension moves and \
which way; never a number. Use "density" / "height" levels only when the brief speaks of density \
or height in words rather than numbers.
- Car-free reads as car_access "none"; "no through traffic" as through_traffic false.
- If the brief contradicts itself, read both statements as given and add one short "notes" entry \
saying what clashes. Do not resolve it here.
Return ONLY one JSON object {"readings": [{"key": ..., "signals": {...}}, ...]} with one reading \
per brief, in order, each with the brief's "key". No prose, no code fences."""

EXPECTATION_SYSTEM_PROMPT = """You are an experienced urban designer acting as the reference for a \
generative urban design tool. For each item you get a design brief written by a designer (it may be \
empty or vague) and a short numeric site summary. Say what a competent urban designer would deliver \
for that brief on that site. You answer in a chat, so give numbers only (no drawings), each with a \
range and one short line of rationale.

Rules:
- Numbers the brief states (FSI, homes, people, built-up area, maximum height or storeys, open \
space %, car-free) are requirements: your expected values must honour them. Homes and people \
convert to floor area at typical sizes for the city (say which in "why").
- If the brief contradicts itself (e.g. FSI 6 but at most 3 storeys), a stated maximum (height, \
storeys, open space minimum) wins over a stated target (FSI); give what can really be built.
- Mode "comply": the code limits in the site summary cap the result. Mode "explore": the code is \
only a baseline, not a limit.
- Named places (e.g. Barcelona Eixample, Haussmann Paris, Manhattan, Siena) mean their measured \
real character: typical FSI, heights, block sizes, street pattern and building types, scaled to \
this site. Feel words (cozy, luxury, walkable, green, dense, quiet) mean their usual design \
reading. With no design words at all, propose what fits the city and the surroundings.
- Safety always holds (fire spacing between buildings, workable streets).
- Metric definitions (use exactly these):
  fsi = total built floor area / whole site area (streets and parks included);
  height_max_m = height of the tallest building, metres;
  block_area_m2 = mean area of the street-bounded blocks inside the site, m2;
  block_aspect = mean long side / short side of those blocks (1.0 = square), at least 1.0;
  open_share = public and communal open space (parks, plazas, courtyards) / site area, 0-1;
  pedestrian_share = pedestrian-only street length / all street length inside the site, 0-1;
  typology = the building type holding most of the floor area, one of: closed_perimeter_block \
(continuous street walls round a courtyard), open_perimeter_block (perimeter with gaps), \
terrace_row (attached row houses), semi_detached, detached_pavilion (villas / free-standing low \
blocks), courtyard_house (low houses round their own courts), tower_in_park (free-standing towers \
in open space), slab (long mid/high-rise bars), point_block_on_podium (towers on a podium), \
informal_organic (fine-grain irregular low-rise); "acceptable" lists up to 3 other types that \
would also be right;
  typology_mix = the share of built floor area per type, using those same type names, summing to 1;
  street_pattern = grid (streets mostly in two perpendicular directions), organic (many \
directions, irregular), mixed;
  car_access = none (no car streets inside), limited (some), full.
- "unmeasured": up to 5 short phrases for features you expect that these numbers cannot capture \
(e.g. "chamfered corners").
Return ONLY one JSON object {"expectations": [...]} with one answer per item, in order, each with \
the item's "key". No prose, no code fences."""

PARAPHRASE_SYSTEM_PROMPT = f"""You rewrite design briefs for a test harness. For each brief, write \
exactly {PARAPHRASES} paraphrases that a different designer might have written to ask for the same \
thing.

Rules:
- Keep every number exactly as it is (FSI, homes, people, built-up area, heights, storeys, open \
space %), keep every named place, and keep every requirement. Do not add requirements, do not drop \
any, do not resolve a contradiction the brief contains.
- Vary the wording, the order of the sentences, the register (terse note, full sentences, a client \
email) and the phrasing of the numbers ("FSI 3" / "a floor space index of 3" / "FSI of about 3" is \
fine; "FSI 3.5" is not).
- Keep each paraphrase under 80 words. All {PARAPHRASES} must differ from each other.
Return ONLY one JSON object {{"paraphrases": [{{"key": ..., "paraphrases": [...]}}, ...]}} with one \
entry per brief, in order, each with the brief's "key". No prose, no code fences."""

INSTRUCTIONS = (
    "Return ONLY one JSON object (no prose, no code fences) that validates against this JSON "
    "Schema, with one answer per item below, in the same order and with the same keys."
)


def _schema_json(model: type[BaseModel]) -> str:
    return json.dumps(model.model_json_schema(), sort_keys=True, separators=(",", ":"))


class TaskSpec:
    """Everything that defines one teacher task: prompt, schema, batch size, payload and parser."""

    def __init__(self, task: Task, version: str, system_prompt: str, batch: int,
                 wrapper: type[BaseModel], key: str) -> None:
        self.task = task
        self.version = version
        self.system_prompt = system_prompt
        self.batch = batch
        self.wrapper = wrapper
        self.list_key = key

    def schema_json(self) -> str:
        return _schema_json(self.wrapper)

    def extra_schema(self) -> tuple[str, str] | None:
        """A second schema block, when the wrapper cannot carry it. The ``reading`` task's
        ``signals`` object is the generated UPS ``BriefSignals``: the teacher is shown that schema
        itself, so a label is written in the product's own contract and a UPS change re-reads."""
        if self.task != "reading":
            return None
        from pingala_schema.models import BriefSignals

        return ("The \"signals\" object of every reading must validate against this JSON Schema; "
                "leave out every property the brief does not state or clearly imply",
                _schema_json(BriefSignals))

    def prompt_digest(self) -> str:
        extra = self.extra_schema()
        body = (f"{self.version}\n{self.system_prompt}\n{INSTRUCTIONS}\n{self.schema_json()}"
                f"\n{extra[1] if extra else ''}")
        return hashlib.sha256(body.encode()).hexdigest()[:12]

    def payload(self, item: Mapping[str, Any], key: str) -> dict[str, Any]:
        """The only per-item data sent: a batch-local key, the brief text and (expectation only)
        the numeric site summary. No ids, geometry, files or code clause text."""
        out: dict[str, Any] = {"key": key, "brief": item["brief"]["text"]}
        if self.task == "expectation":
            out["site"] = {k: v for k, v in (item.get("site") or {}).items() if k != "error"}
        return out

    def stdin(self, batch: Sequence[Mapping[str, Any]]) -> tuple[str, list[str]]:
        keys = [f"s{i + 1}" for i in range(len(batch))]
        items = [self.payload(it, k) for it, k in zip(batch, keys, strict=True)]
        body = json.dumps(items, ensure_ascii=False, indent=1)
        label = {"reading": "Briefs", "expectation": "Items", "paraphrase": "Briefs"}[self.task]
        extra = self.extra_schema()
        blocks = [INSTRUCTIONS, f"JSON Schema:\n{self.schema_json()}"]
        if extra:
            blocks.append(f"{extra[0]}:\n{extra[1]}")
        blocks.append(f"{label}:\n{body}")
        return "\n\n".join(blocks), keys

    def parse(self, text: str, keys: Sequence[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Valid answers by key, plus the problems (missing keys, invalid answers)."""
        from pingala_intent.claude_code_llm import extract_json

        problems: list[str] = []
        try:
            raw = extract_json(text)
        except ValueError as exc:
            return {}, [f"no JSON: {exc}"]
        items = raw.get(self.list_key) if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return {}, [f"no '{self.list_key}' list"]
        member = self.wrapper.model_fields[self.list_key].annotation.__args__[0]  # type: ignore[union-attr]
        got: dict[str, dict[str, Any]] = {}
        for i, item in enumerate(items):
            if isinstance(item, dict) and "key" not in item and i < len(keys):
                item["key"] = keys[i]
            try:
                answer = member.model_validate(item)
            except ValidationError as exc:
                key = item.get("key") if isinstance(item, dict) else f"#{i}"
                problems.append(f"{key}: {exc.errors()[0].get('msg', 'invalid')[:120]}")
                continue
            if answer.key in keys:
                got[answer.key] = answer.model_dump(mode="json")
        problems += [f"{k}: missing" for k in keys if k not in got]
        return got, problems


def spec(task: Task) -> TaskSpec:
    if task == "reading":
        return TaskSpec("reading", READING_VERSION, READING_SYSTEM_PROMPT, TEACHER_BATCH,
                        ReadingBatch, "readings")
    if task == "expectation":
        return TaskSpec("expectation", EXPECTATION_VERSION, EXPECTATION_SYSTEM_PROMPT,
                        TEACHER_BATCH, ExpectationBatch, "expectations")
    if task == "paraphrase":
        return TaskSpec("paraphrase", PARAPHRASE_VERSION, PARAPHRASE_SYSTEM_PROMPT,
                        PARAPHRASE_BATCH, ParaphraseBatch, "paraphrases")
    raise ValueError(f"unknown task {task!r}")


# ------------------------------------------------------------------------------ the loop


def cli_transport(env_file: Path | None, cache_dir: Path) -> tuple[Transport, str]:
    """The product's Claude Code transport, with the teacher's longer timeout."""
    from pingala_rnd.conformance.oracle import claude_model

    model = claude_model(env_file, cache_dir=cache_dir, timeout_s=TEACHER_TIMEOUT_S)

    async def send(stdin: str, system_prompt: str) -> tuple[str | None, str | None]:
        text = await model._ask(stdin, system_prompt, "teacher batch")
        return text, (None if text is not None else model.last_fallback_reason)

    return send, model.model_id


class Teacher:
    """Batched, cached, budgeted teacher labels under ``<root>/teacher``.

    One ledger for every task, so the budget is a single number the owner can reason about.
    """

    def __init__(self, root: Path, transport: Transport | None, model_id: str = "fake",
                 budget: int = DEFAULT_TEACHER_BUDGET) -> None:
        self.dir = root / "teacher"
        self.transport = transport
        self.model_id = model_id
        self.ledger = Ledger(self.dir / "calls.jsonl", budget)

    def labels_path(self, task: Task) -> Path:
        return self.dir / f"labels-{task}-{spec(task).prompt_digest()}.json"

    def batch_dir(self, task: Task) -> Path:
        return self.dir / "batches" / task / spec(task).prompt_digest()

    def labels(self, task: Task) -> dict[str, dict[str, Any]]:
        try:
            return dict(json.loads(self.labels_path(task).read_text("utf-8"))["labels"])
        except (OSError, ValueError, KeyError):
            return {}

    def _save(self, task: Task, labels: Mapping[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.labels_path(task).write_text(json.dumps({
            "task": task, "version": spec(task).version, "prompt": spec(task).prompt_digest(),
            "model": self.model_id, "labels": dict(sorted(labels.items())),
        }, indent=1, ensure_ascii=False), encoding="utf-8")

    def reparse(self, task: Task) -> dict[str, dict[str, Any]]:
        """Labels refilled from every cached batch answer with the current parser (free)."""
        sp = spec(task)
        labels = self.labels(task)
        folder = self.batch_dir(task)
        changed = False
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                cached = json.loads(path.read_text("utf-8"))
            except ValueError:
                continue
            ids, keys = cached.get("ids") or [], cached.get("keys") or []
            if not cached.get("answer") or all(i in labels for i in ids):
                continue
            got, _ = sp.parse(cached["answer"], keys)
            for cid, k in zip(ids, keys, strict=False):
                if k in got and cid not in labels:
                    labels[cid] = {**got[k], "key": k}
                    changed = True
        if changed:
            self._save(task, labels)
        return labels

    def run(self, task: Task, items: Sequence[Mapping[str, Any]], *,
            max_calls: int | None = None, retry_invalid: bool = True, workers: int = 1,
            log: Callable[[str], None] = print) -> dict[str, Any]:
        """Label every item without a valid cached label; returns the run status.

        ``workers`` batches are in flight at once (one CLI child process each). Everything that
        touches the ledger, the cache or the label file runs on the one event loop, so there is no
        lock and no interleaved write. The order batches are *started* in is the sorted item order,
        so a resumed run repeats the same work; the order they *finish* in does not change any
        label, only the log.
        """
        sp = spec(task)
        labels = self.reparse(task)
        todo = [i for i in sorted(items, key=lambda i: i["id"]) if i["id"] not in labels]
        batches = [todo[i:i + sp.batch] for i in range(0, len(todo), sp.batch)]
        status: dict[str, Any] = {
            "task": task, "version": sp.version, "prompt": sp.prompt_digest(),
            "model": self.model_id, "stopped": None, "calls": 0, "labelled": len(labels),
            "items": len(items), "batches": len(batches), "workers": max(1, workers),
        }
        state = {"calls": 0}

        def take_call() -> str | None:
            """Reserve one call against ``max_calls`` and the ledger, or say why not."""
            if max_calls is not None and state["calls"] >= max_calls:
                return "max_calls"
            if not self.ledger.allow():
                return "budget"
            if self.transport is None:
                return "no_transport"
            state["calls"] += 1
            return None

        async def one(batch: Sequence[Mapping[str, Any]]) -> None:
            stdin, keys = sp.stdin(batch)
            digest = hashlib.sha256(stdin.encode()).hexdigest()[:16]
            cached = self.batch_dir(task) / f"{digest}.json"
            span = f"{batch[0]['id']}..{batch[-1]['id']}"
            text: str | None = None
            if cached.is_file():
                text = json.loads(cached.read_text("utf-8")).get("answer")
            for attempt in range(2):
                if text is None:
                    if status["stopped"]:
                        return
                    why = take_call()
                    if why is not None:
                        status["stopped"] = status["stopped"] or why
                        status.setdefault("stopped_at", batch[0]["id"])
                        return
                    text, reason = await self.transport(stdin, sp.system_prompt)  # type: ignore[misc]
                    self.ledger.record(f"teacher:{task}", ok=text is not None, reason=reason,
                                       batch=[i["id"] for i in batch])
                    if text is None:
                        status["stopped"] = status["stopped"] or f"cli:{reason}"
                        status.setdefault("stopped_at", batch[0]["id"])
                        return
                    self.batch_dir(task).mkdir(parents=True, exist_ok=True)
                    cached.write_text(json.dumps(
                        {"ids": [i["id"] for i in batch], "keys": keys, "model": self.model_id,
                         "answer": text}, ensure_ascii=False), encoding="utf-8")
                got, problems = sp.parse(text, keys)
                for item, k in zip(batch, keys, strict=True):
                    if k in got:
                        labels[item["id"]] = {**got[k], "key": k}
                self._save(task, labels)
                if problems:
                    log(f"{task} {span}: {len(problems)} problems: " + "; ".join(problems[:3]))
                if problems and retry_invalid and attempt == 0 and len(got) < len(keys) // 2:
                    cached.unlink(missing_ok=True)
                    text = None
                    continue
                break
            log(f"{task} {span}: {len(labels)} labelled")

        async def drive() -> None:
            gate = asyncio.Semaphore(max(1, workers))

            async def guarded(batch: Sequence[Mapping[str, Any]]) -> None:
                async with gate:
                    if not status["stopped"]:
                        await one(batch)

            await asyncio.gather(*(guarded(b) for b in batches))

        if batches:
            asyncio.run(drive())
        status.update(calls=state["calls"], labelled=len(labels), used_total=self.ledger.used(),
                      budget=self.ledger.budget)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"status-{task}.json").write_text(json.dumps(status, indent=1),
                                                     encoding="utf-8")
        return status


# ------------------------------------------------------------------------------ free labels


def import_oracle_answers(answers_path: Path, out: Path) -> dict[str, Any]:
    """Turn the conformance oracle's 500 cached answers into ``expectation`` labels (0 calls).

    The oracle asked the same question with the same metric definitions (prompt
    ``conformance-oracle/1.0.0``); it did not ask for ``block_aspect`` or ``typology_mix``, so those
    two fields are simply absent from the imported labels and the students train on fewer rows for
    them. The teacher's model id and the *oracle's* prompt version travel with every row, so an
    imported label is never mistaken for one of this pass's own.
    """
    doc = json.loads(answers_path.read_text("utf-8"))
    labels: dict[str, dict[str, Any]] = {}
    for sid, ans in (doc.get("answers") or {}).items():
        row = {k: ans[k] for k in ("fsi", "height_max_m", "block_area_m2", "open_share",
                                  "pedestrian_share", "typology", "street_pattern", "car_access")
               if k in ans}
        if len(row) < 8:
            continue
        row.update(key=ans.get("key", ""), unmeasured=ans.get("unmeasured") or [],
                   imported_from=doc.get("version"), imported_prompt=doc.get("prompt"))
        labels[f"E{sid}"] = row
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "task": "expectation", "version": doc.get("version"), "prompt": doc.get("prompt"),
        "model": doc.get("model"), "imported": True, "labels": dict(sorted(labels.items())),
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"imported": len(labels), "from": str(answers_path), "to": str(out),
            "model": doc.get("model"), "prompt": doc.get("prompt")}


def merge_labels(*paths: Path) -> dict[str, dict[str, Any]]:
    """Labels from several files, earlier files losing to later ones on a shared id."""
    out: dict[str, dict[str, Any]] = {}
    for path in paths:
        if not path.is_file():
            continue
        doc = json.loads(path.read_text("utf-8"))
        prompt, model = doc.get("prompt"), doc.get("model")
        for cid, row in (doc.get("labels") or {}).items():
            out[cid] = {**row, "teacher_model": row.get("teacher_model", model),
                        "teacher_prompt": row.get("teacher_prompt", prompt)}
    return out


__all__ = [
    "EXPECTATION_VERSION",
    "PARAPHRASES",
    "PARAPHRASE_VERSION",
    "READING_VERSION",
    "TASKS",
    "ExpectationAnswer",
    "ParaphraseAnswer",
    "ReadingAnswer",
    "TaskSpec",
    "Teacher",
    "cli_transport",
    "import_oracle_answers",
    "merge_labels",
    "spec",
]
