"""T039: review quorum properties (research D6; FR-043, FR-044, FR-046).

For any sequence of reviews by up to 7 validators, with required reviews anywhere from 2 to 5:

- an area merges exactly when the distinct approvals of the current round reach the requirement;
- a validator's review never counts twice (a second review is refused);
- a sixth validator is refused with "review panel is full";
- any flag returns the area to review and opens a new round that keeps the item decisions.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pingala_common.errors import PingalaError
from pingala_datahub import review
from pingala_datahub.actor import Actor
from pingala_datahub.db import Database
from pingala_datahub.models import (
    MAX_REVIEWERS,
    REVIEW_LAYERS,
    Area,
    AreaVersion,
    Base,
    LibraryVersion,
    OrgDataSettings,
    Review,
    ValidationAction,
)
from sqlalchemy import func, select

ORG = "org-quorum"
events = st.lists(
    st.tuples(
        st.integers(min_value=0, max_value=6), st.sampled_from(["approved"] * 4 + ["flagged"])
    ),
    min_size=1,
    max_size=14,
)


def fresh_db(root: Path) -> Database:
    db = Database(f"sqlite:///{(root / 'q.db').as_posix()}")
    Base.metadata.create_all(db.engine)
    return db


def seed(db: Database, required: int) -> str:
    with db.session() as s:
        s.add(OrgDataSettings(org_id=ORG, required_reviews=required, source_switches={}))
        area = Area(
            org_id=ORG,
            name="Quorum",
            cells=["g5:1:1"],
            origin="background",
            project_ids=[],
            meta={},
        )
        s.add(area)
        s.flush()
        version = AreaVersion(
            area_id=area.id,
            number=1,
            status="open",
            required_reviews=required,
            layers=[
                {
                    "layer": layer,
                    "review_state": "not_started",
                    "lease_holder": None,
                    "lease_expires_at": None,
                }
                for layer in REVIEW_LAYERS
            ],
        )
        s.add(version)
        s.flush()
        # a decision made in round one must survive a return to review
        s.add(
            ValidationAction(
                area_version_id=version.id,
                actor_id="val-x",
                layer="code",
                item_ids=[f"code_pack:{area.id}"],
                action="accept",
            )
        )
        return version.id


def actor(index: int) -> Actor:
    return Actor(
        kind="user",
        id=f"val-{index}",
        org_id=ORG,
        capabilities=frozenset({"validator"}),
        name=f"Validator {index}",
    )


def current(db: Database) -> str:
    with db.session() as s:
        version = (
            s.execute(select(AreaVersion).order_by(AreaVersion.number.desc())).scalars().first()
        )
        assert version is not None
        return version.id


def attempt(db: Database, hooks: review.ReviewHooks, avid: str, who: Actor, outcome: str) -> Any:
    """What the validation window does: open each layer, mark it reviewed, then submit."""
    try:
        with db.session() as s:
            for layer in REVIEW_LAYERS:
                review.claim(s, who, avid, layer)
                review.complete_layer(s, who, avid, layer)
            return review.submit_review(
                s,
                who,
                avid,
                outcome=outcome,
                notes="Road width is wrong" if outcome == "flagged" else None,
                hooks=hooks,
            )
    except PingalaError as exc:
        return exc


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(required=st.integers(min_value=2, max_value=5), sequence=events)
def test_quorum_rules_hold_for_any_review_sequence(
    required: int, sequence: list[tuple[int, str]]
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = fresh_db(Path(tmp))
        hooks = review.ReviewHooks(storage_root=Path(tmp))
        seed(db, required)
        started: list[int] = []  # reviewers of the current round, in order
        completed: set[int] = set()
        approvals: set[int] = set()
        merged = False
        rounds = 1
        for index, outcome in sequence:
            avid = current(db)
            result = attempt(db, hooks, avid, actor(index), outcome)
            if merged:
                assert isinstance(result, PingalaError) and result.code == "CONFLICT"
                continue
            if index in completed:
                assert isinstance(result, PingalaError), "a reviewer must not count twice"
                assert "already reviewed" in result.message
                continue
            if index not in started and len(started) >= MAX_REVIEWERS:
                assert isinstance(result, PingalaError)
                assert "review panel for this area is full" in result.message
                continue
            assert isinstance(result, dict), result
            if index not in started:
                started.append(index)
            completed.add(index)
            if outcome == "flagged":
                assert result["status"] == "returned" and not result["merged"]
                started, completed, approvals = [], set(), set()
                rounds += 1
                continue
            approvals.add(index)
            merged = len(approvals) >= required
            assert result["merged"] is merged
            assert result["status"] == ("merged" if merged else "awaiting_reviews")

        with db.session() as s:
            versions = list(s.execute(select(AreaVersion).order_by(AreaVersion.number)).scalars())
            assert len(versions) == rounds
            assert [v.status for v in versions[:-1]] == ["returned"] * (rounds - 1)
            last = versions[-1]
            assert (last.status == "merged") is merged
            counted = {
                r.reviewer_id
                for r in s.execute(
                    select(Review).where(Review.area_version_id == last.id)
                ).scalars()
                if r.outcome == "approved"
            }
            assert (len(counted) >= required) is merged
            for version in versions:
                n = s.execute(
                    select(func.count(Review.id)).where(Review.area_version_id == version.id)
                ).scalar_one()
                assert n <= MAX_REVIEWERS
            # item decisions are kept across rounds
            area = s.get(Area, last.area_id)
            assert area is not None
            kept = review.latest_by_item(review.area_actions(s, area))
            assert f"code_pack:{area.id}" in kept
            assert s.execute(select(func.count(LibraryVersion.id))).scalar_one() == 0  # no cells
        db.dispose()


def test_second_review_by_same_validator_is_refused(tmp_path: Path) -> None:
    db = fresh_db(tmp_path)
    hooks = review.ReviewHooks(storage_root=tmp_path)
    avid = seed(db, 2)
    first = attempt(db, hooks, avid, actor(0), "approved")
    assert first["status"] == "awaiting_reviews"
    again = attempt(db, hooks, avid, actor(0), "approved")
    assert isinstance(again, PingalaError) and again.code == "CONFLICT"
    assert "different validator" in again.message
    second = attempt(db, hooks, avid, actor(1), "approved")
    assert second["merged"] is True and second["message"].startswith("Verified")
    db.dispose()


def test_sixth_reviewer_sees_the_panel_is_full(tmp_path: Path) -> None:
    db = fresh_db(tmp_path)
    hooks = review.ReviewHooks(storage_root=tmp_path)
    avid = seed(db, 5)
    for index in range(5):
        with db.session() as s:
            review.claim(s, actor(index), avid, "streets")
            review.release(s, actor(index), avid, "streets")
    with db.session() as s:
        detail = review.area_detail(s, actor(5), avid)
        queue = review.review_queue(s, actor(5))
    assert detail["my_role"] == "panel_full"
    assert queue["areas"][0]["can_review"] is False and queue["areas"][0]["reviewers"] == 5
    result = attempt(db, hooks, avid, actor(5), "approved")
    assert isinstance(result, PingalaError)
    assert result.message.startswith("The review panel for this area is full")
    db.dispose()


def test_required_reviews_setting_applies_to_unmerged_areas(tmp_path: Path) -> None:
    db = fresh_db(tmp_path)
    hooks = review.ReviewHooks(storage_root=tmp_path)
    avid = seed(db, 3)
    admin = Actor(kind="user", id="admin", org_id=ORG, capabilities=frozenset({"data_admin"}))
    defaults = {"required_reviews": 2, "context_band_m": 300.0}
    assert attempt(db, hooks, avid, actor(0), "approved")["merged"] is False
    assert attempt(db, hooks, avid, actor(1), "approved")["merged"] is False
    with db.session() as s:
        for bad in (1, 6, "3"):
            try:
                review.patch_settings(
                    s, admin, defaults, required_reviews=bad, context_band_m=None, hooks=hooks
                )
            except PingalaError as exc:
                assert exc.code == "VALIDATION_FAILED" and "2 to 5" in exc.message
            else:  # pragma: no cover
                raise AssertionError(f"{bad!r} accepted")
        out = review.patch_settings(
            s, admin, defaults, required_reviews=2, context_band_m=None, hooks=hooks
        )
        assert out["required_reviews"] == 2
    with db.session() as s:
        version = s.get(AreaVersion, avid)
        assert version is not None and version.status == "merged"
    db.dispose()
