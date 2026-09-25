"""Volume conservation (kernel 0.8.0): the built-up area is a volume that is always consumed.

The goal built-up area is ``BUA = min(FSI target, FSI cap) x site area``. It is allocated to the
plots once, and every massing (the design and its two previews) consumes exactly that allocation:

    floor plate area x floors = allocated BUA, per plot (within :data:`TOL`, geometric precision)

- **Allocation** (water filling): each plot's share is proportional to what the height policy
  suggests there (suggested floors x the typology's full plate at that height), clamped between
  a least building and the plot's capacity (the most floor area it takes below its height cap:
  plates may fill the buildable region there). Capped plots hand their excess to the others.
- **Solving a plot** at its allocation, spacing to the buildings already placed included (the
  global spacing floor is an exclusion zone around them; party walls stay attached at any height):
  a footprint that shrinks (spacing, set-backs, courts, a tower plate) goes up in floors; a height
  that is lowered grows the plate. Three modes:

  - ``as_designed``: the typology's plate (its coverage, depth, tower plate), as few floors as
    that takes; only a plot at its height cap grows its plate into the buildable region;
  - ``max_height``: every building at its height cap, the smallest plate that holds the
    allocation (plates stay usable: towers at least 12 m across);
  - ``max_footprint``: plates fill the buildable region after its margins (set-backs, gaps,
    courts, the code's coverage), the fewest floors.
- **Closing the loop**: what a plot cannot place (spacing, the code check) goes to the plots with
  room left, largest room first. BUA is lost only when every plot that could take it is at its
  height cap; the shortfall is reported with the caps that bind, never hidden.
- **Spacing** between plots is resolved by reshaping (the plot re-solved around its neighbours:
  a smaller plate, more floors, or a staggered plate), not by removing floors.

Deterministic: plots are visited by allocation then id; no randomness.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any

from shapely import STRtree, make_valid, union_all
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from pingala_kernel import validation
from pingala_kernel.core import FLOOR_HEIGHT_M, Ctx, overlay, polygons, r3, snap
from pingala_kernel.heightpolicy import Policy
from pingala_kernel.validation import ATTACHED_M, required_gap


def _sound(geom: BaseGeometry) -> BaseGeometry:
    """``geom`` in a state GEOS can measure against.

    GEOS walks an invalid ring's edge list in ``distance`` and ``buffer``; on a degenerate or
    self-touching footprint that is an access violation, which kills the process rather than
    raising (seen on conformance scenarios C0339 and C0390, kernel 0.8.0). Repairing once per
    call, rather than per neighbour pair, keeps the guard off the hot path.
    """
    if geom.is_empty:
        return geom
    if not all(math.isfinite(v) for v in geom.bounds):
        return Polygon()
    return geom if geom.is_valid else make_valid(geom)


#: plate x floors within this share of the allocation counts as consuming it
TOL = 0.01
MODES = ("as_designed", "max_height", "max_footprint")
#: least usable plate (m2) a building keeps; towers and point blocks: a 12 m plate
MIN_PLATE_M2 = 25.0
MIN_TOWER_PLATE_M2 = 144.0
#: rounds of handing unplaced floor area to plots with room
TOP_UP_ROUNDS = 3
#: passes of the spacing check <-> reshape loop
SPACING_PASSES = 4


def _margin(distance: float) -> float:
    return 0.05 + 0.005 * distance


@dataclass
class Slot:
    """One plot in the volume plan."""

    plan: Any
    desired: int
    weight: float = 0.0
    capacity: float = 0.0
    capacity_floors: int = 0
    #: the most floor area at or below the typology's character height (kernel 0.8.0)
    capacity_character: float = 0.0
    least: float = 0.0
    alloc: float = 0.0
    alloc_initial: float = 0.0

    @property
    def pid(self) -> str:
        return str(self.plan.parcel.id)


@dataclass
class Placed:
    """The massing of one plot in one mode."""

    floors: int
    footprint: Polygon
    base_m: float = 0.0

    @property
    def height(self) -> float:
        return self.base_m + self.floors * FLOOR_HEIGHT_M

    @property
    def gross(self) -> float:
        return self.floors * float(self.footprint.area)


@dataclass
class Result:
    """A mode's massing: plot id -> placed building, and what could not be placed."""

    mode: str
    placed: dict[str, Placed] = field(default_factory=dict)
    alloc: dict[str, float] = field(default_factory=dict)
    shortfall_m2: float = 0.0
    reshaped: int = 0
    removed: int = 0
    #: plots that could not take more floor area in this mode (not tried again)
    full: set[str] = field(default_factory=set)


class Volume:
    """The volume plan of one generation (see the module doc)."""

    def __init__(
        self,
        ctx: Ctx,
        plans: list[Any],
        desired: dict[str, int],
        policy: Policy | None,
        goal_m2: float,
    ) -> None:
        self.ctx = ctx
        self.policy = policy
        self.goal = goal_m2
        self.slots = {
            pl.parcel.id: Slot(pl, desired.get(pl.parcel.id, pl.min_floors)) for pl in plans
        }
        self.order: list[str] = []
        #: fixed obstacles per plot id (podiums of other plots in the previews)
        self.fixed: dict[str, list[tuple[Polygon, float]]] = {}
        self._near: dict[str, list[str]] = {}
        self._index_neighbours()

    # -------------------------------------------------------------------------- neighbours

    def _index_neighbours(self) -> None:
        pids = sorted(self.slots)
        geoms = [self.slots[p].plan.parcel.geom for p in pids]
        if not geoms:
            return
        top = max(
            (s.plan.cap_floors * FLOOR_HEIGHT_M + FLOOR_HEIGHT_M for s in self.slots.values()),
            default=0.0,
        )
        reach = required_gap(top, top) + 2.0
        tree = STRtree(geoms)
        for i, pid in enumerate(pids):
            near = [int(j) for j in tree.query(geoms[i].buffer(reach)) if int(j) != i]
            self._near[pid] = sorted(pids[j] for j in near)

    # -------------------------------------------------------------------------- probes

    def _envelope_ok(self, slot: Slot, fp: Polygon, height: float) -> bool:
        """The street envelope (a model suggestion) holds, or the building is no taller than
        its typology's least floors (the envelope never rules a typology out)."""
        if self.policy is None:
            return True
        if height <= slot.plan.min_floors * FLOOR_HEIGHT_M + 1e-6:
            return True
        cap = self.policy.envelope_cap(slot.pid, fp, float(slot.plan.front))
        return height <= cap + 1e-6

    def _least(self, slot: Slot) -> float:
        d = slot.plan.design
        return MIN_TOWER_PLATE_M2 if d is not None and d.plate_m is not None else MIN_PLATE_M2

    def full(
        self,
        slot: Slot,
        floors: int,
        free: bool,
        exclude: BaseGeometry | None = None,
        base: float = 0.0,
    ) -> Polygon | None:
        """The fullest footprint at ``floors`` (None when the height is not allowed there)."""
        fp = slot.plan.shaped(floors, math.inf, exclude, free)
        if fp is None or not self._envelope_ok(slot, fp, base + floors * FLOOR_HEIGHT_M):
            return None
        return fp

    # -------------------------------------------------------------------------- allocation

    def _character(self, slot: Slot) -> int:
        plan = slot.plan
        return int(
            min(
                plan.cap_floors,
                max(plan.min_floors, getattr(plan, "character_floors", plan.cap_floors)),
            )
        )

    def allocate(self) -> None:
        """Water-fill the goal over the plots (module doc): first within each typology's
        character height, above it only for what the character heights cannot hold."""
        for s in self.slots.values():
            plan = s.plan
            best, best_n = 0.0, 0
            char = self._character(s)
            best_char = 0.0
            for n in range(plan.cap_floors, plan.min_floors - 1, -1):
                if best > 0 and n * plan.base.area <= best_char + 1e-6 and n <= char:
                    break
                fp = self.full(s, n, True)
                if fp is None:
                    continue
                gross = n * float(fp.area)
                if gross > best + 1e-6:
                    best, best_n = gross, n
                if n <= char and gross > best_char:
                    best_char = gross
            s.capacity, s.capacity_floors = best, best_n
            s.capacity_character = min(best_char, best)
            want = min(max(s.desired, plan.min_floors), plan.cap_floors)
            fp = self.full(s, want, False)
            if fp is None:
                fp = next(
                    (
                        g
                        for n in range(want, plan.min_floors - 1, -1)
                        if (g := self.full(s, n, False)) is not None
                    ),
                    None,
                )
            s.weight = want * float(fp.area) if fp is not None else best * 0.5
            s.least = min(best, plan.min_floors * self._least(s))
        live = [s for s in self.slots.values() if s.capacity > 0]
        total_cap = sum(s.capacity for s in live)
        char_cap = sum(max(s.capacity_character, min(s.least, s.capacity)) for s in live)
        if total_cap <= self.goal:
            for s in live:
                s.alloc = s.capacity
        elif char_cap >= self.goal:  # the character heights hold the goal

            def fill(lam: float) -> float:
                return sum(
                    min(max(s.capacity_character, s.least), max(s.least, lam * s.weight))
                    for s in live
                )

            lam = self._solve_fill(fill, live)
            for s in live:
                s.alloc = min(
                    s.capacity,
                    min(max(s.capacity_character, s.least), max(s.least, lam * s.weight)),
                )
        else:  # above the character heights only for what they cannot hold

            def fill(lam: float) -> float:
                return sum(
                    min(s.capacity, max(s.capacity_character, s.least) + lam * s.weight)
                    for s in live
                )

            lam = self._solve_fill(fill, live)
            for s in live:
                s.alloc = min(s.capacity, max(s.capacity_character, s.least) + lam * s.weight)
        for s in self.slots.values():
            s.alloc_initial = s.alloc
        self.order = sorted(
            (s.pid for s in live), key=lambda p: (-round(self.slots[p].alloc, 3), p)
        )

    def _solve_fill(self, fill: Any, live: list[Slot]) -> float:
        """The least multiplier at which ``fill`` reaches the goal (bisection)."""
        hi = max((s.capacity / s.weight for s in live if s.weight > 0), default=1.0) + 1.0
        lo = 0.0
        for _ in range(80):
            mid = (lo + hi) / 2
            if fill(mid) >= self.goal:
                hi = mid
            else:
                lo = mid
        return hi

    # -------------------------------------------------------------------------- solving

    def _ground(self, res: Result, pid: str) -> list[tuple[Polygon, float]]:
        out: list[tuple[Polygon, float]] = []
        got = res.placed.get(pid)
        if got is not None:
            out.append((got.footprint, got.height))
        out += self.fixed.get(pid, [])
        return [(g, h) for g, h in ((_sound(g), h) for g, h in out) if not g.is_empty]

    def _need(self, pid: str, q: str, height: float, hq: float, strict: bool) -> float:
        """Clear distance plot ``pid`` at ``height`` keeps to plot ``q``: the global spacing
        floor; ``strict``: towers also keep their typology's ``k x height`` to other towers
        (W2a's air between towers, tried first)."""
        need = required_gap(height, hq)
        if strict and q in self.slots:
            d, dq = self.slots[pid].plan.design, self.slots[q].plan.design
            if (
                d is not None
                and dq is not None
                and d.plate_m is not None
                and dq.plate_m is not None
            ):
                need = max(need, d.gap_to_height * max(height, hq))
        return need

    def _exclusion(
        self, res: Result, pid: str, region: BaseGeometry, height: float, strict: bool = False
    ) -> tuple[BaseGeometry | None, list[str]]:
        parts: list[BaseGeometry] = []
        exempt: list[str] = []
        region = _sound(region)
        if region.is_empty:
            return None, exempt
        for q in self._near.get(pid, []):
            for g, hq in self._ground(res, q):
                need = self._need(pid, q, height, hq, strict)
                d = float(region.distance(g))
                if d >= need + _margin(need):
                    continue
                if d <= ATTACHED_M:
                    exempt.append(q)
                    continue
                parts.append(g.buffer(need + _margin(need), quad_segs=8))
        return (union_all(parts) if parts else None), exempt

    def _spacing_ok(
        self, res: Result, pid: str, fp: Polygon, height: float, strict: bool = False
    ) -> list[str]:
        bad: list[str] = []
        clean = _sound(fp)
        for q in self._near.get(pid, []):
            for g, hq in self._ground(res, q):
                d = float(clean.distance(g)) if not clean.is_empty else math.inf
                if d <= ATTACHED_M:
                    continue
                if d >= self._need(pid, q, height, hq, strict) - 0.01:
                    continue
                bad.append(q)
        return sorted(set(bad))

    def _try(
        self,
        res: Result,
        slot: Slot,
        n: int,
        target: float | None,
        free: bool,
        base: float,
        strict: bool = False,
    ) -> Polygon | None:
        """A footprint at ``n`` floors of ``target`` m2 (None = the fullest) that keeps the
        spacing floor to every placed building and the street envelope."""
        region = slot.plan.region(n)
        if region is None:
            return None
        h = base + n * FLOOR_HEIGHT_M
        exclude, exempt = self._exclusion(res, slot.pid, region, h, strict)
        want = math.inf if target is None else target
        for _ in range(2):
            fp = slot.plan.shaped(n, want, exclude, free)
            if fp is None or not self._envelope_ok(slot, fp, h):
                return None
            bad = [q for q in self._spacing_ok(res, slot.pid, fp, h, strict) if q in exempt]
            if not bad:
                if self._spacing_ok(res, slot.pid, fp, h, strict):
                    return None
                return fp
            extra = []
            for q in bad:
                for g, hq in self._ground(res, q):
                    need = self._need(slot.pid, q, h, hq, strict)
                    extra.append(g.buffer(need + _margin(need), quad_segs=8))
            exclude = union_all([x for x in [exclude, *extra] if x is not None])
            exempt = [q for q in exempt if q not in bad]
        return None

    def solve_plot(
        self,
        res: Result,
        slot: Slot,
        target: float,
        mode: str,
        base: float = 0.0,
        fallback: Placed | None = None,
        ceiling: int | None = None,
    ) -> Placed | None:
        """The plot's building consuming ``target`` m2 in ``mode``, or its most floor area when
        it cannot hold ``target`` (the caller hands the rest on); None when nothing fits.
        ``fallback`` (the previews): the design's own building for the plot, kept when the mode
        finds no shape of its own that holds ``target`` and it still keeps the spacing."""
        plan = slot.plan
        lo_n, hi_n = plan.min_floors, plan.cap_floors
        if ceiling is not None:
            hi_n = min(hi_n, ceiling)
        if hi_n < lo_n:
            return None
        least = self._least(slot)
        best: Placed | None = None
        strict = False

        def consider(n: int, fp: Polygon | None) -> Placed | None:
            nonlocal best
            if fp is None:
                return None
            got = Placed(n, fp, base)
            if best is None or got.gross > best.gross + 1e-6:
                best = got
            return got if got.gross >= target * (1 - TOL) else None

        jump = [0]

        def exact(n: int, free: bool) -> Placed | None:
            full = self._try(res, slot, n, None, free, base, strict)
            if full is None:
                return None
            if n * full.area < target * (1 - TOL):
                consider(n, full)
                # the fullest plate only shrinks with height: fewer than target / plate floors
                # can never hold the target
                jump[0] = max(jump[0], math.ceil(target * (1 - TOL) / max(full.area, 1e-6)))
                return None
            per = target / n
            if per < least - 1e-6:
                return None
            return consider(n, self._try(res, slot, n, per, free, base, strict))

        start = max(lo_n, min(hi_n, math.ceil(target / max(plan.base.area, 1.0) - 1e-9)))

        def run() -> Placed | None:
            if mode == "max_height":
                for n in range(hi_n, lo_n - 1, -1):
                    got = exact(n, False) or exact(n, True)
                    if got is not None:
                        return got
            elif mode == "max_footprint":
                jump[0] = 0
                n = start
                while n <= hi_n:
                    got = exact(n, True)
                    if got is not None:
                        return got
                    n = max(n + 1, jump[0])
            else:
                # the typology's plate up to its character height, then a plate grown into the
                # buildable region at that height; above the character only when it must
                char = max(lo_n, min(hi_n, self._character(slot)))
                for top, bottom in ((char, start), (hi_n, char + 1)):
                    jump[0] = 0
                    n = max(bottom, start)
                    while n <= top:
                        got = exact(n, False)
                        if got is not None:
                            return got
                        n = max(n + 1, jump[0])
                    for n in range(top, max(bottom, lo_n) - 1, -1):  # the plate grows instead
                        got = exact(n, True)
                        if got is not None:
                            return got
            return None

        if plan.design is not None and plan.design.plate_m is not None and mode == "as_designed":
            strict = True  # towers: first with k x height of air to the other towers
            got = run()
            if got is not None:
                return got
            strict = False
            if best is not None and best.gross < target * (1 - TOL):
                best = None  # the strict pass's partial result is not kept over a full one
        got = run()
        if got is not None:
            return got
        if mode != "as_designed":
            # a preview keeps the plot's floor area before its own extreme: taller or fuller
            # neighbours placed first can leave no room for this mode's shape
            alt = self.solve_plot(res, slot, target, "as_designed", base)
            if alt is not None and alt.gross >= target * (1 - TOL):
                return alt
            if alt is not None and (best is None or alt.gross > best.gross):
                best = alt
        if (
            fallback is not None
            and fallback.gross >= target * (1 - TOL)
            and (best is None or fallback.gross > best.gross)
            and not self._spacing_ok(res, slot.pid, fallback.footprint, fallback.height)
        ):
            return fallback
        return best

    def _settled(self, slot: Slot, got: Placed, mode: str) -> bool:
        """The design's building is already what ``mode`` makes of the plot: at its height cap
        for ``max_height``, at its typology's least floors for ``max_footprint``."""
        if mode == "max_height":
            return bool(got.floors >= slot.plan.cap_floors)
        # max_footprint: already as low as it goes, or at the plot's capacity (the most floor
        # area the plot holds; fewer floors cannot hold it)
        return bool(
            got.floors <= slot.plan.min_floors or got.gross >= slot.capacity * (1 - TOL)
        )

    def solve(
        self,
        mode: str,
        allocs: dict[str, float],
        bases: dict[str, float],
        goal: float | None = None,
        fallbacks: dict[str, Placed] | None = None,
    ) -> Result:
        res = Result(mode, alloc=dict(allocs))
        fallbacks = fallbacks or {}
        for pid in self.order:
            target = allocs.get(pid, 0.0)
            if target <= 0:
                continue
            fb = fallbacks.get(pid)
            if (
                fb is not None
                and self._settled(self.slots[pid], fb, mode)
                and not (self._spacing_ok(res, pid, fb.footprint, fb.height))
            ):
                res.placed[pid] = fb  # the design's building is already this mode's answer
                continue
            got = self.solve_plot(res, self.slots[pid], target, mode, bases.get(pid, 0.0), fb)
            if got is not None:
                res.placed[pid] = got
        self.top_up(res, bases, goal)
        return res

    def top_up(
        self, res: Result, bases: dict[str, float] | None = None, goal: float | None = None
    ) -> None:
        """Hand what plots could not place to the plots with room (module doc), up to ``goal``
        (default: the design's goal)."""
        bases = bases or {}
        goal = self.goal if goal is None else goal
        for pid in list(res.alloc):
            got = res.placed.get(pid)
            gross = got.gross if got is not None else 0.0
            if gross < res.alloc[pid] * (1 - TOL):
                res.alloc[pid] = gross
        full = res.full
        # first within the typologies' character heights, then above them
        rounds = [True] * TOP_UP_ROUNDS + [False] * TOP_UP_ROUNDS
        tried: set[tuple[str, bool]] = set()
        for within in rounds:
            need = goal - sum(res.alloc.values())
            if need <= goal * 1e-4 + 1.0:
                break
            def spare_of(p: str, within: bool = within) -> float:
                s = self.slots[p]
                top = s.capacity_character if within else s.capacity
                return float(top - res.placed[p].gross)

            room = sorted(
                (
                    (spare_of(p), p)
                    for p in res.placed
                    if p not in full
                    and (p, within) not in tried
                    and spare_of(p) > max(1.0, TOL * res.placed[p].gross)
                ),
                key=lambda x: (-round(x[0], 3), x[1]),
            )
            moved = False
            for spare, pid in room:
                if need <= 1.0:
                    break
                cur = res.placed[pid]
                target = cur.gross + min(need, spare)
                keep = res.placed.pop(pid)
                ceiling = self._character(self.slots[pid]) if within else None
                got = self.solve_plot(
                    res,
                    self.slots[pid],
                    target,
                    res.mode,
                    bases.get(pid, keep.base_m),
                    ceiling=ceiling,
                )
                if got is None or got.gross <= cur.gross + 1.0:
                    res.placed[pid] = keep
                    tried.add((pid, within))
                    if not within:
                        full.add(pid)
                    continue
                res.placed[pid] = got
                need -= got.gross - cur.gross
                res.alloc[pid] = got.gross
                moved = True
            if not moved and not within:
                break
        res.shortfall_m2 = max(0.0, goal - sum(res.alloc.values()))

    # -------------------------------------------------------------------------- spacing

    def resolve_spacing(self, res: Result, grounds: Any, reshape: Any) -> int:
        """Spacing check <-> reshape loop over whole plots (``grounds()``: plot id -> its
        buildings, a tower and its podium). Returns the number of plots reshaped."""
        count = 0
        for _ in range(SPACING_PASSES):
            now = grounds()
            flat = [b for pid in sorted(now) for b in now[pid]]
            pairs, _checked = validation.spacing_pairs(flat)
            if not pairs:
                break
            done: set[str] = set()
            for p in sorted(pairs, key=lambda p: (p.distance - p.required, p.a, p.b)):
                if p.a in done or p.b in done:
                    continue
                a = res.alloc.get(p.a, 0.0)
                b = res.alloc.get(p.b, 0.0)
                pid = p.a if (a, p.a) <= (b, p.b) else p.b
                if pid not in now:
                    continue
                reshape(pid)
                done.add(pid)
                count += 1
        return count


# ------------------------------------------------------------------------------ reporting


def summary(
    ctx: Ctx, res: Result, buildings: list[Any], goal: float, site_area: float
) -> dict[str, Any]:
    """``previews.<mode>.metrics`` (UPS 1.10.0, RFC-0019)."""
    fsi_b = [b for b in buildings if getattr(b, "counts_in_fsi", True)]
    built = sum(float(b.footprint.area) * b.floors for b in fsi_b)
    heights = sorted(float(b.height) for b in fsi_b)
    floors = sorted(int(b.floors) for b in fsi_b)
    pairs, _ = validation.spacing_pairs(buildings)
    out: dict[str, Any] = {
        "fsi": r3(built / site_area) if site_area > 0 else 0.0,
        "built_area_m2": round(built, 1),
        "goal_built_area_m2": round(goal, 1),
        "shortfall_m2": round(max(0.0, goal - built) if goal - built > goal * TOL else 0.0, 1),
        "buildings": len(fsi_b),
        "coverage": r3(sum(float(b.footprint.area) for b in buildings) / site_area)
        if site_area > 0
        else 0.0,
        "spacing_violations": len(pairs),
    }
    if heights:
        out.update(
            height_min_m=r3(heights[0]),
            height_max_m=r3(heights[-1]),
            height_median_m=r3(statistics.median(heights)),
            floors_min=floors[0],
            floors_max=floors[-1],
        )
    return out


def podium_ring(podium: Polygon, tower_before: Polygon, tower_after: Polygon) -> Polygon | None:
    """A podium kept as designed around a preview's tower plate (parking, not FSI)."""
    slab = snap(overlay("union", podium, tower_before))
    ring = overlay("difference", slab, tower_after)
    part = max(
        polygons(snap(ring)), key=lambda g: (g.area, g.centroid.x, g.centroid.y), default=None
    )
    return part if part is not None and part.area >= MIN_PLATE_M2 else None


__all__ = ["MODES", "TOL", "Placed", "Result", "Slot", "Volume", "podium_ring", "summary"]
