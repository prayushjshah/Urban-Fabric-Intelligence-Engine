"""Generate UPS bindings from JSON Schema (source of truth, ADR-0002).

Outputs:
  python/pingala_schema/models/   Pydantic v2 models (datamodel-code-generator)
  ts/src/index.ts                 TypeScript types (json-schema-to-typescript, via npx)
  proto/ups_v1.proto              Protobuf 3 messages (structural mapping below)

Usage:
  uv run python packages/schema/scripts/generate.py           # write
  uv run python packages/schema/scripts/generate.py --check   # fail if outputs drift
"""

from __future__ import annotations

import argparse
import filecmp
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "jsonschema"
PY_OUT = ROOT / "python" / "pingala_schema" / "models"
TS_OUT = ROOT / "ts" / "src" / "index.ts"
PROTO_OUT = ROOT / "proto" / "ups_v1.proto"

TOP_LEVEL = [
    "CitySample", "Analysis", "MetricValue", "FormVector", "FeelVector", "FabricFingerprint", "SiteContext",
    "HardConstraint", "UserLimits", "DesignIntent", "Conflict", "Lock", "DesignVariant", "GuidelineRule",
    "ExportBundle", "Problem", "Envelope", "Provenance", "DatasetRecord", "VersionStamp",
    # UPS 1.3.0 (RFC-0003..0008)
    "Brief", "BriefSignals", "BriefReading", "PrecedentMatch", "PrecedentSearchResult", "BlendResult",
    "HeadlineMetric", "FeelScores", "CodeRef", "LayerManifest", "DesignOption",
    # UPS 1.4.0 (RFC-0011, RFC-0012)
    "ContextStreet", "ContextFeature",
    # UPS 1.5.0 (RFC-0013)
    "BuildableMetrics",
    # UPS 1.6.0 (RFC-0014, data provenance)
    "DataRef",
    # UPS 1.9.0 (RFC-0018, density hierarchy and design mode)
    "DesignMode", "DensityBasis", "BaselineReport", "BriefQuantity", "FeelDimension",
    # UPS 1.10.0 (RFC-0019, massing previews)
    "PreviewMetrics", "PreviewBuilding", "MassingPreview",
]


# --------------------------------------------------------------------------------------------- bundling


def _load_all() -> dict[str, dict[str, Any]]:
    return {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(SCHEMAS.glob("*.schema.json"))}


def bundle() -> dict[str, Any]:
    """Merge all files into one schema with a flat $defs table (refs rewritten to #/$defs/Name)."""
    files = _load_all()
    defs: dict[str, Any] = {}
    root_name = {name: data.get("title", name).replace(" ", "") for name, data in files.items()}

    def rewrite(node: Any, current: str) -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if k == "$ref" and isinstance(v, str):
                    file, _, pointer = v.partition("#")
                    file = file or current
                    target = pointer.rsplit("/", 1)[-1] if pointer else root_name[file]
                    out[k] = f"#/$defs/{target}"
                elif k in ("$schema", "$id"):
                    continue
                elif k == "$defs":
                    continue
                else:
                    out[k] = rewrite(v, current)
            return out
        if isinstance(node, list):
            return [rewrite(v, current) for v in node]
        return node

    for name, data in files.items():
        for def_name, def_schema in data.get("$defs", {}).items():
            defs[def_name] = rewrite(def_schema, name)
        body = {k: v for k, v in data.items() if k not in ("$defs", "$schema", "$id")}
        if "type" in body or "oneOf" in body:
            defs[root_name[name]] = rewrite(body, name)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "UPS",
        "type": "object",
        "properties": {n: {"$ref": f"#/$defs/{n}"} for n in TOP_LEVEL},
        "$defs": defs,
    }


# --------------------------------------------------------------------------------------------- python


def gen_python(out_dir: Path, bundled: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "datamodel_code_generator",
         "--input", str(bundled), "--input-file-type", "jsonschema",
         "--output", str(out_dir / "__init__.py"),
         "--output-model-type", "pydantic_v2.BaseModel",
         "--target-python-version", "3.12",
         "--use-standard-collections", "--use-union-operator", "--field-constraints",
         "--use-title-as-name", "--collapse-root-models", "--disable-timestamp",
         "--custom-file-header", "# GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py.",
         ],
        check=True,
    )


# --------------------------------------------------------------------------------------------- typescript


def gen_ts(out_file: Path, bundled: Path) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx is None:
        raise SystemExit("npx not found: install Node (see quickstart) to generate TypeScript bindings")
    result = subprocess.run(
        [npx, "--yes", "json-schema-to-typescript@15.0.4", "--input", str(bundled), "--unreachableDefinitions",
         "--no-additionalProperties", "--bannerComment",
         "/* GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py. */"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    )
    out_file.write_text(result.stdout.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------------------------- protobuf


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[_\-]", name) if part)


class ProtoWriter:
    """Structural JSON Schema → proto3. Objects become messages, arrays repeated, enums proto enums;
    unions and free-form objects map to google.protobuf.Value/Struct."""

    def __init__(self, defs: dict[str, Any]) -> None:
        self.defs = defs
        self.messages: dict[str, str] = {}

    def resolve(self, schema: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in schema:
            return self.defs[schema["$ref"].rsplit("/", 1)[-1]]
        if "allOf" in schema and schema["allOf"] and "$ref" in schema["allOf"][0]:
            return self.defs[schema["allOf"][0]["$ref"].rsplit("/", 1)[-1]]
        return schema

    def field_type(self, schema: dict[str, Any], ctx: str) -> tuple[str, bool]:
        """Return (proto type, repeated)."""
        if "$ref" in schema:
            name = schema["$ref"].rsplit("/", 1)[-1]
            target = self.defs[name]
            if target.get("type") == "object" and "properties" in target:
                self.message(name, target)
                return name, False
            return self.field_type(target, name)
        if "allOf" in schema and schema["allOf"] and "$ref" in schema["allOf"][0]:
            return self.field_type(schema["allOf"][0], ctx)
        if "oneOf" in schema or "anyOf" in schema:
            return "google.protobuf.Value", False
        t = schema.get("type")
        if "enum" in schema or "const" in schema:
            return "string", False
        if t == "array":
            inner, _ = self.field_type(schema.get("items", {}), ctx)
            return inner, True
        if t == "object":
            if "properties" in schema:
                self.message(ctx, schema)
                return ctx, False
            return "google.protobuf.Struct", False
        return {"string": "string", "number": "double", "integer": "int64", "boolean": "bool"}.get(
            t or "", "google.protobuf.Value"), False

    def message(self, name: str, schema: dict[str, Any]) -> None:
        if name in self.messages:
            return
        self.messages[name] = ""  # reserve to break cycles
        lines = [f"message {name} {{"]
        for idx, (prop, sub) in enumerate(schema.get("properties", {}).items(), start=1):
            ptype, repeated = self.field_type(sub, name + _pascal(prop))
            if repeated and ptype.startswith("google.protobuf.Value"):
                ptype = "google.protobuf.ListValue"
                repeated = False
            label = "repeated " if repeated else ""
            lines.append(f"  {label}{ptype} {_snake(prop)} = {idx};")
        lines.append("}")
        self.messages[name] = "\n".join(lines)

    def render(self) -> str:
        for name in TOP_LEVEL:
            self.field_type({"$ref": f"#/$defs/{name}"}, name)
        header = [
            "// GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py.",
            'syntax = "proto3";',
            "package pingala.ups.v1;",
            'import "google/protobuf/struct.proto";',
            "",
        ]
        return "\n".join(header) + "\n\n".join(self.messages[k] for k in sorted(self.messages)) + "\n"


def gen_proto(out_file: Path, bundled_schema: dict[str, Any]) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(ProtoWriter(bundled_schema["$defs"]).render(), encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------------------------- main


def generate(target_root: Path) -> None:
    bundled_schema = bundle()
    with tempfile.TemporaryDirectory() as tmp:
        bundled = Path(tmp) / "ups.bundle.json"
        bundled.write_text(json.dumps(bundled_schema, indent=2), encoding="utf-8")
        gen_python(target_root / PY_OUT.relative_to(ROOT), bundled)
        gen_ts(target_root / TS_OUT.relative_to(ROOT), bundled)
    gen_proto(target_root / PROTO_OUT.relative_to(ROOT), bundled_schema)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if generated files are out of date")
    args = parser.parse_args()
    if not args.check:
        generate(ROOT)
        print("UPS bindings generated")
        return
    with tempfile.TemporaryDirectory() as tmp:
        generate(Path(tmp))
        drift = [
            str(rel) for rel in (PY_OUT.relative_to(ROOT) / "__init__.py", TS_OUT.relative_to(ROOT), PROTO_OUT.relative_to(ROOT))
            if not (ROOT / rel).exists() or not filecmp.cmp(Path(tmp) / rel, ROOT / rel, shallow=False)
        ]
    if drift:
        raise SystemExit("Generated UPS bindings are stale: " + ", ".join(drift))
    print("UPS bindings up to date")


if __name__ == "__main__":
    main()
