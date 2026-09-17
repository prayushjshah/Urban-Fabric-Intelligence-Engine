"""Schema version negotiation and envelope handling (T019)."""

from __future__ import annotations

import pytest

from pingala_schema import SchemaValidationError, make_envelope, negotiate_version
from pingala_schema import factories as f
from pingala_schema.envelope import UnsupportedSchemaVersion, open_envelope


@pytest.mark.parametrize("version", ["1.0.0", "1.4.2", "1.0.9"])
def test_same_major_accepted(version: str) -> None:
    assert negotiate_version(version) == version


@pytest.mark.parametrize("version", ["2.0.0", "0.9.0", "banana"])
def test_other_major_rejected_with_typed_code(version: str) -> None:
    with pytest.raises(UnsupportedSchemaVersion) as exc:
        negotiate_version(version)
    assert exc.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_envelope_round_trip() -> None:
    env = make_envelope("DesignIntent", f.design_intent())
    assert env["schema_version"] == "1.1.0"
    assert open_envelope(env, "DesignIntent")["id"] == f.design_intent()["id"]


def test_envelope_rejects_future_major() -> None:
    env = make_envelope("SiteContext", f.site_context())
    env["schema_version"] = "2.0.0"
    with pytest.raises(UnsupportedSchemaVersion):
        open_envelope(env, "SiteContext")


def test_envelope_rejects_wrong_type_and_invalid_payload() -> None:
    env = make_envelope("SiteContext", f.site_context())
    with pytest.raises(ValueError, match="Expected DesignIntent"):
        open_envelope(env, "DesignIntent")
    bad = f.site_context()
    bad["area_ha"] = 500
    with pytest.raises(SchemaValidationError):
        make_envelope("SiteContext", bad)
