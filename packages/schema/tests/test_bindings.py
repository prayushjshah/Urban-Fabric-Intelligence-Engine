"""Generated bindings agree with the JSON Schema fixtures (UPS 1.3.0)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pingala_schema.models as models
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
PROTO = ROOT / "proto" / "ups_v1.proto"


def _valid_cases() -> list[tuple[str, Path]]:
    return [
        (t.name, p)
        for t in sorted(FIXTURES.iterdir())
        if t.is_dir() and hasattr(models, t.name)
        for p in sorted((t / "valid").glob("*.json"))
    ]


@pytest.mark.contract
@pytest.mark.parametrize(("obj_type", "path"), _valid_cases(), ids=lambda v: getattr(v, "stem", v))
def test_valid_fixtures_round_trip_through_pydantic(obj_type: str, path: Path) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    model = getattr(models, obj_type).model_validate(payload)
    assert model.model_dump(mode="json", exclude_unset=True, by_alias=True) == payload


def _fields(message: str) -> dict[str, int]:
    body = re.search(
        rf"^message {message} {{\n(.*?)^}}", PROTO.read_text(encoding="utf-8"), re.S | re.M
    )
    assert body, message
    return {
        m[1]: int(m[2])
        for m in re.finditer(r"^\s+(?:repeated )?[\w.]+ (\w+) = (\d+);", body[1], re.M)
    }


# Protobuf numbers fields by position (scripts/generate.py), so UPS 1.3.0 fields must be appended last.
APPENDED = {
    "VersionStamp": {"analysis_versions": 8, "kernel_options": 9},
    "DatasetRecord": {"source_version": 12},
    "ProvenanceCodeRef": {"rule_id": 3},
    "CitySample": {"layers": 15},
    "FormVector": {"origin": 6},
    "FeelVector": {"origin": 8},
    "HardConstraint": {"depends_on_design": 8, "review_status": 9},
    "DesignIntent": {"brief_reading": 26, "uses": 27},
    "DesignIntentOpenSpace": {"catchment_m": 5},
    "DesignIntentMassing": {"plot_amalgamation": 10, "podium": 11},
    "Conflict": {"rule_kind": 8, "code_ref": 9},
    "DesignVariant": {"content_hash": 20, "option": 21, "mode": 22, "previews": 23},
    "DesignVariantBuildings": {"base_m": 11, "structure": 12, "typology": 13},
    "DesignVariantScores": {"overall": 5, "open_space": 6, "breathability": 7},
    "DesignVariantMetrics": {"fsi_exempt_area_m2": 7, "fsi_permissible": 8, "buildable": 9},
    # UPS 1.5.0 (RFC-0013)
    "DesignVariantBlocks": {"courtyard": 3, "typology": 4},
    "DesignIntentBlocks": {"courtyard_presence": 7, "typology": 8, "typology_mix": 9},
    "KernelOptions": {"podium": 2, "typology": 3},
    # UPS 1.4.0 (RFC-0012)
    "SiteContextContext": {"streets": 6, "features": 7},
    # UPS 1.6.0 (RFC-0014)
    "Provenance": {"data_ref": 6},
    # UPS 1.7.0 (RFC-0015)
    "DesignVariantConstraintReport": {"unchecked": 3},
    "SiteContextCodePack": {"zone_basis": 5},
    "DesignVariantConstraintReportViolations": {
        "element_ids": 5,
        "kind": 6,
        "outcome": 7,
        "unit": 8,
        "source": 9,
        "code_ref": 10,
        "review_status": 11,
    },
}


@pytest.mark.parametrize("message", sorted(APPENDED))
def test_new_proto_fields_are_appended(message: str) -> None:
    fields = _fields(message)
    for name, number in APPENDED[message].items():
        assert fields.get(name) == number, (message, name, fields)
