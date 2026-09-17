"""Structural lint of the pgvector migrations (no database needed).

Parses every file with pglast (libpg_query, the PostgreSQL parser) and checks the schema shape the
store code relies on: tables, vector dimensions, HNSW cosine indexes and GIN tag indexes.
"""

from __future__ import annotations

import re

import pglast
import pytest
from pglast import ast
from pingala_knowledge.embedding import FEEL_DIM, FORM_DIM, TEXT_DIM
from pingala_knowledge.migrate import migration_files, split_statements
from pingala_knowledge.seed import region_enum


def _statements() -> list[ast.Node]:
    stmts: list[ast.Node] = []
    for f in migration_files():
        for raw in pglast.parse_sql(f.read_text(encoding="utf-8")):
            stmts.append(raw.stmt)
    return stmts


def _all_sql() -> str:
    return "\n".join(f.read_text(encoding="utf-8") for f in migration_files())


def test_files_are_numbered_and_parse() -> None:
    files = migration_files()
    assert [f.name[:4] for f in files] == ["0001", "0002", "0003"]
    for f in files:
        assert split_statements(f.read_text(encoding="utf-8")), f.name


def test_invalid_sql_is_rejected() -> None:
    with pytest.raises(pglast.parser.ParseError):
        split_statements("CREATE TABLE broken (id int,, name text);")


def test_extension_and_schema() -> None:
    stmts = _statements()
    assert any(isinstance(s, ast.CreateExtensionStmt) and s.extname == "vector" for s in stmts)
    assert any(isinstance(s, ast.CreateSchemaStmt) and s.schemaname == "knowledge" for s in stmts)


def _tables() -> dict[str, ast.CreateStmt]:
    return {
        s.relation.relname: s
        for s in _statements()
        if isinstance(s, ast.CreateStmt) and s.relation.schemaname == "knowledge"
    }


def test_tables_exist() -> None:
    assert {
        "schema_migrations",
        "samples",
        "form_vectors",
        "feel_vectors",
        "text_embeddings",
    } <= set(_tables())


def _vector_dims(table: ast.CreateStmt) -> dict[str, int]:
    dims: dict[str, int] = {}
    for elt in table.tableElts:
        if isinstance(elt, ast.ColumnDef):
            names = [n.sval for n in elt.typeName.names]
            if names[-1] == "vector":
                dims[elt.colname] = elt.typeName.typmods[0].val.ival
    return dims


def test_vector_dimensions_match_code() -> None:
    tables = _tables()
    assert _vector_dims(tables["form_vectors"]) == {"embedding": FORM_DIM}
    assert _vector_dims(tables["feel_vectors"]) == {"embedding": FEEL_DIM}
    assert _vector_dims(tables["text_embeddings"]) == {"embedding": TEXT_DIM}


def test_hnsw_cosine_indexes() -> None:
    hnsw = {
        s.relation.relname: s
        for s in _statements()
        if isinstance(s, ast.IndexStmt) and s.accessMethod == "hnsw"
    }
    assert set(hnsw) == {"form_vectors", "feel_vectors", "text_embeddings"}
    for stmt in hnsw.values():
        (param,) = stmt.indexParams
        assert param.name == "embedding"
        assert [o.sval for o in param.opclass] == ["vector_cosine_ops"]


def test_gin_tag_indexes() -> None:
    gin = {
        s.indexParams[0].name
        for s in _statements()
        if isinstance(s, ast.IndexStmt)
        and s.accessMethod == "gin"
        and s.relation.relname == "samples"
    }
    assert {"style_tags", "era_tags"} <= gin


def test_samples_licence_and_provenance_columns() -> None:
    cols = {e.colname for e in _tables()["samples"].tableElts if isinstance(e, ast.ColumnDef)}
    assert {
        "region",
        "climate_zone",
        "style_tags",
        "era_tags",
        "licence_summary",
        "licences",
        "vectors_provenance",
    } <= cols


def test_region_check_matches_city_sample_schema() -> None:
    sql = _all_sql()
    m = re.search(r"region\s+IN\s*\((.*?)\)\)", sql, flags=re.S)
    assert m, "region CHECK constraint not found"
    regions = re.findall(r"'([a-z_]+)'", m.group(1))
    assert tuple(regions) == region_enum()


def test_foreign_keys_cascade() -> None:
    sql = _all_sql()
    assert sql.count("REFERENCES knowledge.samples (id) ON DELETE CASCADE") == 3
