"""The Claude oracle: what Claude, in a chat, expects for each scenario and its edit (numbers only).

Called through the local Claude Code CLI exactly as the product's brief reader calls it
(``pingala_intent.claude_code_llm.ClaudeCodeIntentModel``: print mode, one turn, no tools, MCP,
skills or customisations, a replaced system prompt, an empty working directory, an allow-listed
environment). Settings come from the app's settings code (``IntentModelSettings``, reading
``.env``); nothing from ``.env`` is printed or stored.

**What is sent** (and nothing else): the fixed oracle prompt (:data:`ORACLE_SYSTEM_PROMPT`), the
answer schema, and per scenario a batch-local key (``s1`` ... ``s10``: not a scenario id), the
synthetic brief text, a site summary (city, size, shape, surroundings as numbers, the code
baseline as numbers, the mode) and the edit text. No files, ids, geometry or code clause text.

**Batches** of :data:`BATCH` scenarios per call; every answer is validated
(:class:`OracleAnswer`) and cached on disk (``<root>/oracle``), so reruns and resumes cost
nothing. A :class:`Ledger` counts real CLI calls against a budget (default 120 for the night,
shared with the Claude edit reader); on a usage limit the loop stops cleanly and records where.

:data:`ORACLE_VERSION` pins the prompt: a changed prompt is a new version (new cache), so reruns
of the same version are comparable. Tests use a fake transport, never a real model.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ORACLE_VERSION = "conformance-oracle/1.0.0"
BATCH = 10
DEFAULT_BUDGET = 120
ORACLE_TIMEOUT_S = 420.0

Typology = Literal[
    "closed_perimeter_block", "open_perimeter_block", "terrace_row", "semi_detached",
    "detached_pavilion", "courtyard_house", "tower_in_park", "slab", "point_block_on_podium",
    "informal_organic",
]
EditMetric = Literal[
    "fsi", "height_max_m", "block_area_m2", "open_share", "pedestrian_share", "on_street_parking"
]


class Range(BaseModel):
    model_config = ConfigDict(extra="ignore")

    expected: float
    lo: float
    hi: float
    why: str = ""

    @model_validator(mode="after")
    def _order(self) -> Range:
        if self.lo > self.hi:
            self.lo, self.hi = self.hi, self.lo
        if self.lo < 0:
            raise ValueError("negative range")
        return self


class TypologyAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    primary: Typology
    acceptable: list[Typology] = Field(default_factory=list, max_length=3)
    why: str = ""


class PatternAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: Literal["grid", "mixed", "organic"]
    why: str = ""


class CarAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: Literal["none", "limited", "full"]
    why: str = ""


class Effect(BaseModel):
    model_config = ConfigDict(extra="ignore")

    metric: EditMetric
    direction: Literal["up", "down", "same"]
    ratio_lo: float | None = None
    ratio_hi: float | None = None
    why: str = ""

    @model_validator(mode="after")
    def _order(self) -> Effect:
        lo, hi = self.ratio_lo, self.ratio_hi
        if lo is not None and hi is not None and lo > hi:
            self.ratio_lo, self.ratio_hi = self.ratio_hi, self.ratio_lo
        return self


class EditAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    effects: list[Effect] = Field(default_factory=list, max_length=6)
    typology_after: TypologyAnswer | None = None
    street_pattern_after: PatternAnswer | None = None
    why: str = ""


class OracleAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    fsi: Range
    height_max_m: Range
    block_area_m2: Range
    open_share: Range
    pedestrian_share: Range
    typology: TypologyAnswer
    street_pattern: PatternAnswer
    car_access: CarAnswer
    edit: EditAnswer
    unmeasured: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _shares(self) -> OracleAnswer:
        for name in ("open_share", "pedestrian_share"):
            r = getattr(self, name)
            if r.hi > 1.0 and r.hi <= 100.0:  # answered in percent
                r.expected, r.lo, r.hi = r.expected / 100, r.lo / 100, r.hi / 100
            if r.hi > 1.0:
                raise ValueError(f"{name} is a share 0-1")
        return self


class OracleBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    answers: list[OracleAnswer]


ORACLE_SYSTEM_PROMPT = """You are an experienced urban designer acting as the reference for a \
test harness of a generative urban design tool. For each scenario you get a design brief written \
by a designer (it may be empty or vague), a short site summary, and one edit the designer asks \
for afterwards. Say what a competent urban designer would deliver for that brief on that site, \
and what the edit should change. You answer in a chat, so give numbers only (no drawings), each \
with a range and one short line of rationale.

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
  open_share = public and communal open space (parks, plazas, courtyards) / site area, 0-1;
  pedestrian_share = pedestrian-only street length / all street length inside the site, 0-1;
  typology = the building type holding most of the floor area, one of: closed_perimeter_block \
(continuous street walls round a courtyard), open_perimeter_block (perimeter with gaps), \
terrace_row (attached row houses), semi_detached, detached_pavilion (villas / free-standing \
low blocks), courtyard_house (low houses round their own courts), tower_in_park (free-standing \
towers in open space), slab (long mid/high-rise bars), point_block_on_podium (towers on a \
podium), informal_organic (fine-grain irregular low-rise); "acceptable" lists up to 3 other \
types that would also be right;
  street_pattern = grid (streets mostly in two perpendicular directions), organic (many \
directions, irregular), mixed;
  car_access = none (no car streets inside), limited (some), full.
- Edit: list the metrics the edit should move (1-4 effects) with direction up / down / same and \
the ratio edited value / original value as a range (ratio_lo..ratio_hi). A named-place edit may \
also give typology_after and street_pattern_after. Parameters the edit does not mention should \
stay as they were.
- "unmeasured": up to 5 short phrases for features you expect that these numbers cannot capture \
(e.g. "chamfered corners").
Return ONLY one JSON object {"answers": [...]} with one answer per scenario, in order, each with \
the scenario's "key". No prose, no code fences."""

ORACLE_INSTRUCTIONS = (
    "Return ONLY one JSON object (no prose, no code fences) that validates against this JSON "
    "Schema, with one answer per scenario below, in the same order and with the same keys."
)


def prompt_digest() -> str:
    body = f"{ORACLE_VERSION}\n{ORACLE_SYSTEM_PROMPT}\n{ORACLE_INSTRUCTIONS}\n{schema_json()}"
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def schema_json() -> str:
    return json.dumps(OracleBatch.model_json_schema(), sort_keys=True, separators=(",", ":"))


# ------------------------------------------------------------------------------ what is sent


def scenario_payload(scenario: Mapping[str, Any], key: str) -> dict[str, Any]:
    """The only per-scenario data sent: a batch-local key, the brief text, the site summary
    (without errors) and the edit text."""
    summary = {k: v for k, v in (scenario.get("site_summary") or {}).items() if k != "error"}
    summary.setdefault("city", scenario.get("city"))
    summary.setdefault("area_ha", (scenario.get("site") or {}).get("area_ha"))
    summary.setdefault("mode", scenario.get("mode"))
    return {"key": key, "brief": scenario["brief"]["text"], "site": summary,
            "edit": scenario["edit"]["text"]}


def batch_prompt(scenarios: Sequence[Mapping[str, Any]]) -> tuple[str, list[str]]:
    keys = [f"s{i + 1}" for i in range(len(scenarios))]
    items = [scenario_payload(s, k) for s, k in zip(scenarios, keys, strict=True)]
    body = json.dumps(items, ensure_ascii=False, indent=1)
    return f"{ORACLE_INSTRUCTIONS}\n\nJSON Schema:\n{schema_json()}\n\nScenarios:\n{body}", keys


_EDIT_METRICS = frozenset(EditMetric.__args__)  # type: ignore[attr-defined]
_TYPOLOGIES = frozenset(Typology.__args__)  # type: ignore[attr-defined]


def _clean(item: dict[str, Any]) -> list[str]:
    """Drop parts outside the vocabulary (an effect on a metric we don't measure, an unknown
    acceptable typology) instead of rejecting the whole answer; returns what was dropped."""
    dropped: list[str] = []
    edit = item.get("edit")
    if isinstance(edit, dict) and isinstance(edit.get("effects"), list):
        keep = []
        for eff in edit["effects"]:
            if isinstance(eff, dict) and eff.get("metric") in _EDIT_METRICS:
                keep.append(eff)
            else:
                dropped.append(f"effect {eff.get('metric') if isinstance(eff, dict) else eff}")
        edit["effects"] = keep[:6]
    for key in ("typology",):
        typ = item.get(key)
        if isinstance(typ, dict) and isinstance(typ.get("acceptable"), list):
            ok = [t for t in typ["acceptable"] if t in _TYPOLOGIES]
            dropped += [f"acceptable {t}" for t in typ["acceptable"] if t not in _TYPOLOGIES]
            typ["acceptable"] = ok[:3]
    if isinstance(edit, dict) and isinstance(edit.get("typology_after"), dict):
        typ = edit["typology_after"]
        if typ.get("primary") not in _TYPOLOGIES:
            dropped.append("typology_after")
            edit["typology_after"] = None
        elif isinstance(typ.get("acceptable"), list):
            typ["acceptable"] = [t for t in typ["acceptable"] if t in _TYPOLOGIES][:3]
    if isinstance(item.get("unmeasured"), list):
        item["unmeasured"] = [str(x) for x in item["unmeasured"]][:8]
    return dropped


def parse_batch(text: str, keys: Sequence[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Valid answers by key, and the problems (missing keys, invalid answers)."""
    from pingala_intent.claude_code_llm import extract_json

    problems: list[str] = []
    try:
        raw = extract_json(text)
    except ValueError as exc:
        return {}, [f"no JSON: {exc}"]
    items = raw.get("answers") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}, ["no 'answers' list"]
    got: dict[str, dict[str, Any]] = {}
    for i, item in enumerate(items):
        if isinstance(item, dict) and "key" not in item and i < len(keys):
            item["key"] = keys[i]
        if isinstance(item, dict):
            dropped = _clean(item)
            if dropped:
                problems.append(f"{item.get('key')}: dropped {', '.join(dropped)}")
        try:
            ans = OracleAnswer.model_validate(item)
        except ValidationError as exc:
            key = item.get("key") if isinstance(item, dict) else f"#{i}"
            problems.append(f"{key}: {exc.errors()[0].get('msg', 'invalid')[:120]}")
            continue
        if ans.key in keys:
            got[ans.key] = ans.model_dump()
    problems += [f"{k}: missing" for k in keys if k not in got]
    return got, problems


# ------------------------------------------------------------------------------ budget


class Ledger:
    """Real CLI calls (cache hits are free), appended to ``calls.jsonl``, capped at ``budget``."""

    def __init__(self, path: Path, budget: int = DEFAULT_BUDGET) -> None:
        self.path = path
        self.budget = budget

    def used(self) -> int:
        if not self.path.is_file():
            return 0
        return sum(1 for line in self.path.read_text("utf-8").splitlines() if line.strip())

    def allow(self) -> bool:
        return self.used() < self.budget

    def record(self, what: str, **extra: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "what": what,
                                 **extra}) + "\n")


# ------------------------------------------------------------------------------ transport

#: ``(stdin, system_prompt) -> (answer text | None, failure reason | None)``
Transport = Callable[[str, str], Awaitable[tuple[str | None, str | None]]]


def find_env_file(explicit: Path | None = None) -> Path | None:
    """The app's ``.env``: explicit, ``PINGALA_ENV_FILE``, the working directory, else the
    repository (or its main checkout when this is a worktree). Never read here, only located."""
    if explicit is not None:
        return explicit if explicit.is_file() else None
    env = os.environ.get("PINGALA_ENV_FILE")
    if env and Path(env).is_file():
        return Path(env)
    if Path(".env").is_file():
        return Path(".env").resolve()
    from pingala_rnd.conformance.build import repo_root

    for parent in (repo_root(), *repo_root().parents):
        if (parent / ".env").is_file() and (parent / "pyproject.toml").is_file():
            return parent / ".env"
    return None


def claude_model(env_file: Path | None, *, cache_dir: Path,
                 timeout_s: float | None = None) -> Any:
    """The product's Claude Code model with settings from the app's settings code."""
    from pingala_intent.claude_code_llm import ClaudeCodeIntentModel
    from pingala_intent.gemini_llm import IntentModelSettings

    path = find_env_file(env_file)
    settings = IntentModelSettings(_env_file=path) if path else IntentModelSettings()
    update: dict[str, Any] = {"claude_code_cache_dir": str(cache_dir)}
    if timeout_s is not None:
        update["claude_code_timeout_s"] = timeout_s
    return ClaudeCodeIntentModel(settings.model_copy(update=update))


def cli_transport(env_file: Path | None, cache_dir: Path) -> tuple[Transport, str]:
    model = claude_model(env_file, cache_dir=cache_dir, timeout_s=ORACLE_TIMEOUT_S)

    async def send(stdin: str, system_prompt: str) -> tuple[str | None, str | None]:
        text = await model._ask(stdin, system_prompt, "oracle batch")
        return text, (None if text is not None else model.last_fallback_reason)

    return send, model.model_id


# ------------------------------------------------------------------------------ the loop


class Oracle:
    """Batched, cached, budgeted oracle answers under ``<root>/oracle``."""

    def __init__(self, root: Path, transport: Transport | None, model_id: str = "fake",
                 budget: int = DEFAULT_BUDGET) -> None:
        self.dir = root / "oracle"
        self.transport = transport
        self.model_id = model_id
        self.ledger = Ledger(self.dir / "calls.jsonl", budget)

    @property
    def answers_path(self) -> Path:
        return self.dir / f"answers-{prompt_digest()}.json"

    def batch_dir(self) -> Path:
        return self.dir / "batches" / prompt_digest()

    def answers(self) -> dict[str, dict[str, Any]]:
        try:
            return dict(json.loads(self.answers_path.read_text("utf-8"))["answers"])
        except (OSError, ValueError, KeyError):
            return {}

    def _save_answers(self, answers: Mapping[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.answers_path.write_text(json.dumps(
            {"version": ORACLE_VERSION, "prompt": prompt_digest(), "model": self.model_id,
             "answers": dict(sorted(answers.items()))}, indent=1, ensure_ascii=False),
            encoding="utf-8")

    def reparse(self) -> dict[str, dict[str, Any]]:
        """Answers, filled from every cached batch answer with the current parser (free)."""
        answers = self.answers()
        folder = self.batch_dir()
        changed = False
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                cached = json.loads(path.read_text("utf-8"))
            except ValueError:
                continue
            ids, keys = cached.get("ids") or [], cached.get("keys") or []
            if all(i in answers for i in ids) or not cached.get("answer"):
                continue
            got, _ = parse_batch(cached["answer"], keys)
            for sid, k in zip(ids, keys, strict=False):
                if k in got and sid not in answers:
                    answers[sid] = {**got[k], "key": k}
                    changed = True
        if changed:
            self._save_answers(answers)
        return answers

    def run(self, scenarios: Sequence[Mapping[str, Any]], *, max_calls: int | None = None,
            retry_invalid: bool = True, log: Callable[[str], None] = print) -> dict[str, Any]:
        """Answer every scenario without a valid cached answer; returns the run status."""
        answers = self.reparse()
        todo = [s for s in sorted(scenarios, key=lambda s: s["id"]) if s["id"] not in answers]
        batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        calls = 0
        status = {"stopped": None, "calls": 0, "answered": len(answers), "batches": len(batches)}
        for batch in batches:
            stdin, keys = batch_prompt(batch)
            digest = hashlib.sha256(stdin.encode()).hexdigest()[:16]
            cached = self.batch_dir() / f"{digest}.json"
            text: str | None = None
            if cached.is_file():
                text = json.loads(cached.read_text("utf-8")).get("answer")
            attempts = 0
            while True:
                if text is None:
                    if max_calls is not None and calls >= max_calls:
                        status["stopped"] = "max_calls"
                        break
                    if not self.ledger.allow():
                        status["stopped"] = "budget"
                        break
                    if self.transport is None:
                        status["stopped"] = "no_transport"
                        break
                    text, reason = asyncio.run(self.transport(stdin, ORACLE_SYSTEM_PROMPT))
                    calls += 1
                    self.ledger.record("oracle", ok=text is not None, reason=reason,
                                       batch=[s["id"] for s in batch])
                    if text is None:
                        status["stopped"] = f"cli:{reason}"
                        break
                    self.batch_dir().mkdir(parents=True, exist_ok=True)
                    cached.write_text(json.dumps({"ids": [s["id"] for s in batch], "keys": keys,
                                                  "model": self.model_id, "answer": text},
                                                 ensure_ascii=False), encoding="utf-8")
                got, problems = parse_batch(text, keys)
                for s, k in zip(batch, keys, strict=True):
                    if k in got:
                        answers[s["id"]] = {**got[k], "key": k}
                self._save_answers(answers)
                if problems:
                    log(f"batch {batch[0]['id']}..{batch[-1]['id']}: {len(problems)} problems: "
                        + "; ".join(problems[:3]))
                attempts += 1
                if problems and retry_invalid and attempts < 2 and len(got) < len(keys) // 2:
                    cached.unlink(missing_ok=True)
                    text = None
                    continue
                break
            if status["stopped"]:
                status["stopped_at"] = batch[0]["id"]
                break
            log(f"oracle {batch[0]['id']}..{batch[-1]['id']}: {len(answers)} answered")
        status.update(calls=calls, answered=len(answers), used_total=self.ledger.used(),
                      budget=self.ledger.budget)
        (self.dir / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
        return status


__all__ = [
    "BATCH",
    "ORACLE_SYSTEM_PROMPT",
    "ORACLE_VERSION",
    "Ledger",
    "Oracle",
    "OracleAnswer",
    "batch_prompt",
    "claude_model",
    "cli_transport",
    "find_env_file",
    "parse_batch",
    "prompt_digest",
    "scenario_payload",
]
