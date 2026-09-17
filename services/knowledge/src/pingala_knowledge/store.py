"""Vector store abstraction with two backends.

- ``InMemoryStore``: NumPy cosine similarity; used in dev and tests.
- ``PgVectorStore``: PostgreSQL 16 + pgvector (HNSW, cosine) via psycopg 3; used when
  ``DATABASE_URL`` is reachable. Schema: ``services/knowledge/migrations``.

``open_store`` picks the backend. Both return deterministic orderings (score desc, then key).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

import numpy as np

from pingala_knowledge.embedding import (
    FEEL_DIM,
    FORM_DIM,
    TEXT_DIM,
    TEXT_MODEL,
    Vector,
    cosine,
    feel_embedding,
    form_embedding,
)

if TYPE_CHECKING:
    import psycopg

log = logging.getLogger(__name__)

VectorKind = Literal["form", "feel", "text"]
VECTOR_KINDS: tuple[VectorKind, ...] = ("form", "feel", "text")
DIMS: dict[VectorKind, int] = {"form": FORM_DIM, "feel": FEEL_DIM, "text": TEXT_DIM}


@dataclass(frozen=True)
class SampleRecord:
    id: str
    key: str
    name: str
    city: str
    country: str
    region: str
    climate_zone: str
    style_tags: tuple[str, ...]
    era_tags: tuple[str, ...]
    description: str
    licences: tuple[Mapping[str, Any], ...]
    vectors_provenance: Literal["synthetic-seed", "analysed"]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def licence_summary(self) -> str:
        parts = sorted({f"{lic['licence']} ({lic['source_id']})" for lic in self.licences})
        derived = all(lic.get("derived_only", False) for lic in self.licences)
        return "; ".join(parts) + ("; derived features only" if derived else "")


@dataclass(frozen=True)
class SampleVectors:
    form: Mapping[str, Any]  # UPS FormVector
    feel: Mapping[str, Any]  # UPS FeelVector
    text: Vector
    source_text: str = ""

    def embedding(self, kind: VectorKind) -> Vector:
        if kind == "form":
            return form_embedding(self.form["features"])
        if kind == "feel":
            return feel_embedding(self.feel["scores"])
        return self.text


@dataclass(frozen=True)
class Filters:
    """Metadata filters. Tag filters match when ANY listed tag is present; climate entries are
    Koppen prefixes (``"C"`` matches ``"Cfa"``)."""

    regions: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    climates: tuple[str, ...] = ()
    style_tags: tuple[str, ...] = ()
    era_tags: tuple[str, ...] = ()

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any] | None) -> Filters:
        if not raw:
            return cls()

        def as_tuple(*names: str) -> tuple[str, ...]:
            for name in names:
                value = raw.get(name)
                if value:
                    return (value,) if isinstance(value, str) else tuple(value)
            return ()

        return cls(
            regions=as_tuple("regions", "region"),
            countries=as_tuple("countries", "country"),
            climates=as_tuple("climates", "climate"),
            style_tags=as_tuple("style_tags", "style"),
            era_tags=as_tuple("era_tags", "era"),
        )

    def matches(self, r: SampleRecord) -> bool:
        return (
            (not self.regions or r.region in self.regions)
            and (not self.countries or r.country in self.countries)
            and (not self.climates or any(r.climate_zone.startswith(c) for c in self.climates))
            and (not self.style_tags or bool(set(self.style_tags) & set(r.style_tags)))
            and (not self.era_tags or bool(set(self.era_tags) & set(r.era_tags)))
        )


class VectorStore(Protocol):
    backend: str

    def upsert(self, record: SampleRecord, vectors: SampleVectors) -> None: ...

    def get(self, sample_id: str) -> SampleRecord | None: ...

    def delete(self, sample_id: str) -> None:
        """Remove a sample and its vectors (no-op when absent)."""
        ...

    def get_vectors(self, sample_id: str) -> SampleVectors | None: ...

    def count(self) -> int: ...

    def list_ids(self, filters: Filters) -> list[str]:
        """Ids of samples passing ``filters``, ordered by key."""
        ...

    def nearest(
        self, kind: VectorKind, query: Vector, filters: Filters, k: int
    ) -> list[tuple[str, float]]:
        """Top-k (sample_id, cosine similarity) among samples passing ``filters``."""
        ...

    def similarities(
        self, kind: VectorKind, query: Vector, sample_ids: Sequence[str]
    ) -> dict[str, float]: ...

    def close(self) -> None: ...


def _check_dim(kind: VectorKind, vec: Vector) -> None:
    if vec.shape != (DIMS[kind],):
        raise ValueError(f"{kind} query must have shape ({DIMS[kind]},), got {vec.shape}")


class InMemoryStore:
    backend = "memory"

    def __init__(self) -> None:
        self._records: dict[str, SampleRecord] = {}
        self._vectors: dict[str, SampleVectors] = {}

    def upsert(self, record: SampleRecord, vectors: SampleVectors) -> None:
        for kind in VECTOR_KINDS:
            _check_dim(kind, vectors.embedding(kind))
        self._records[record.id] = record
        self._vectors[record.id] = vectors

    def get(self, sample_id: str) -> SampleRecord | None:
        return self._records.get(sample_id)

    def delete(self, sample_id: str) -> None:
        self._records.pop(sample_id, None)
        self._vectors.pop(sample_id, None)

    def get_vectors(self, sample_id: str) -> SampleVectors | None:
        return self._vectors.get(sample_id)

    def count(self) -> int:
        return len(self._records)

    def list_ids(self, filters: Filters) -> list[str]:
        return sorted(
            (sid for sid, r in self._records.items() if filters.matches(r)),
            key=lambda sid: self._records[sid].key,
        )

    def nearest(
        self, kind: VectorKind, query: Vector, filters: Filters, k: int
    ) -> list[tuple[str, float]]:
        _check_dim(kind, query)
        ids = self.list_ids(filters)
        if not ids or k <= 0:
            return []
        matrix = np.stack([self._vectors[sid].embedding(kind) for sid in ids])
        norms = np.linalg.norm(matrix, axis=1) * float(np.linalg.norm(query))
        with np.errstate(divide="ignore", invalid="ignore"):
            sims = np.where(norms > 0, matrix @ query / norms, 0.0)
        order = sorted(range(len(ids)), key=lambda i: (-float(sims[i]), self._records[ids[i]].key))
        return [(ids[i], float(sims[i])) for i in order[:k]]

    def similarities(
        self, kind: VectorKind, query: Vector, sample_ids: Sequence[str]
    ) -> dict[str, float]:
        _check_dim(kind, query)
        return {
            sid: cosine(self._vectors[sid].embedding(kind), query)
            for sid in sample_ids
            if sid in self._vectors
        }

    def close(self) -> None:
        return None


# ---------------------------------------------------------------------------------------------
# PostgreSQL + pgvector

_TABLES: dict[VectorKind, str] = {
    "form": "knowledge.form_vectors",
    "feel": "knowledge.feel_vectors",
    "text": "knowledge.text_embeddings",
}

_FILTER_SQL = """
      (cardinality(%(regions)s::text[]) = 0 OR s.region = ANY(%(regions)s::text[]))
  AND (cardinality(%(countries)s::text[]) = 0 OR s.country = ANY(%(countries)s::text[]))
  AND (cardinality(%(climates)s::text[]) = 0
       OR EXISTS (SELECT 1 FROM unnest(%(climates)s::text[]) c WHERE s.climate_zone LIKE c || '%%'))
  AND (cardinality(%(style_tags)s::text[]) = 0 OR s.style_tags && %(style_tags)s::text[])
  AND (cardinality(%(era_tags)s::text[]) = 0 OR s.era_tags && %(era_tags)s::text[])
"""


def vector_literal(vec: Iterable[float]) -> str:
    """pgvector text literal, e.g. ``[0.1,0.2]`` (repr keeps float round-trips exact)."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def nearest_sql(kind: VectorKind) -> str:
    table = _TABLES[kind]
    return (
        "SELECT s.id, 1 - (v.embedding <=> %(q)s::vector) AS similarity\n"
        f"FROM {table} v JOIN knowledge.samples s ON s.id = v.sample_id\n"
        f"WHERE {_FILTER_SQL}"
        "ORDER BY v.embedding <=> %(q)s::vector, s.key\n"
        "LIMIT %(k)s"
    )


def filter_params(filters: Filters) -> dict[str, list[str]]:
    return {
        "regions": list(filters.regions),
        "countries": list(filters.countries),
        "climates": list(filters.climates),
        "style_tags": list(filters.style_tags),
        "era_tags": list(filters.era_tags),
    }


class PgVectorStore:
    backend = "pgvector"

    def __init__(self, conn: psycopg.Connection[Any]) -> None:
        self._conn = conn

    @classmethod
    def connect(cls, database_url: str, timeout_s: int = 3) -> PgVectorStore:
        import psycopg

        return cls(psycopg.connect(database_url, connect_timeout=timeout_s, autocommit=False))

    def upsert(self, record: SampleRecord, vectors: SampleVectors) -> None:
        from psycopg.types.json import Jsonb

        for kind in VECTOR_KINDS:
            _check_dim(kind, vectors.embedding(kind))
        form, feel = vectors.form, vectors.feel
        with self._conn.transaction(), self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO knowledge.samples (id, key, name, city, country, region, climate_zone,
                    style_tags, era_tags, description, licence_summary, licences,
                    vectors_provenance, metadata)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET key = EXCLUDED.key, name = EXCLUDED.name,
                    city = EXCLUDED.city, country = EXCLUDED.country, region = EXCLUDED.region,
                    climate_zone = EXCLUDED.climate_zone, style_tags = EXCLUDED.style_tags,
                    era_tags = EXCLUDED.era_tags, description = EXCLUDED.description,
                    licence_summary = EXCLUDED.licence_summary, licences = EXCLUDED.licences,
                    vectors_provenance = EXCLUDED.vectors_provenance, metadata = EXCLUDED.metadata,
                    updated_at = now()
                """,
                (
                    record.id,
                    record.key,
                    record.name,
                    record.city,
                    record.country,
                    record.region,
                    record.climate_zone,
                    list(record.style_tags),
                    list(record.era_tags),
                    record.description,
                    record.licence_summary,
                    Jsonb(list(record.licences)),
                    record.vectors_provenance,
                    Jsonb(dict(record.metadata)),
                ),
            )
            cur.execute(
                """
                INSERT INTO knowledge.form_vectors (sample_id, feature_index_version, dims,
                    features,
                    estimated_mask, embedding, version_stamp)
                VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
                ON CONFLICT (sample_id) DO UPDATE SET
                    feature_index_version = EXCLUDED.feature_index_version, dims = EXCLUDED.dims,
                    features = EXCLUDED.features, estimated_mask = EXCLUDED.estimated_mask,
                    embedding = EXCLUDED.embedding, version_stamp = EXCLUDED.version_stamp
                """,
                (
                    record.id,
                    form["feature_index_version"],
                    len(form["features"]),
                    list(form["features"]),
                    form.get("estimated_mask"),
                    vector_literal(vectors.embedding("form")),
                    Jsonb(form["version_stamp"]),
                ),
            )
            cur.execute(
                """
                INSERT INTO knowledge.feel_vectors (sample_id, scores, description, confidence,
                    embedding, version_stamp)
                VALUES (%s, %s, %s, %s, %s::vector, %s)
                ON CONFLICT (sample_id) DO UPDATE SET scores = EXCLUDED.scores,
                    description = EXCLUDED.description, confidence = EXCLUDED.confidence,
                    embedding = EXCLUDED.embedding, version_stamp = EXCLUDED.version_stamp
                """,
                (
                    record.id,
                    Jsonb(feel["scores"]),
                    feel["description"],
                    feel["confidence"],
                    vector_literal(vectors.embedding("feel")),
                    Jsonb(feel["version_stamp"]),
                ),
            )
            cur.execute(
                """
                INSERT INTO knowledge.text_embeddings (sample_id, model, source_text, embedding)
                VALUES (%s, %s, %s, %s::vector)
                ON CONFLICT (sample_id) DO UPDATE SET model = EXCLUDED.model,
                    source_text = EXCLUDED.source_text, embedding = EXCLUDED.embedding
                """,
                (record.id, TEXT_MODEL, vectors.source_text, vector_literal(vectors.text)),
            )

    def delete(self, sample_id: str) -> None:
        # Vector tables reference samples ON DELETE CASCADE (migrations/0003_vectors.sql).
        with self._conn.transaction(), self._conn.cursor() as cur:
            cur.execute("DELETE FROM knowledge.samples WHERE id = %s", (sample_id,))

    def get(self, sample_id: str) -> SampleRecord | None:
        with self._conn.cursor() as cur:
            cur.execute(
                """SELECT id, key, name, city, country, region, climate_zone, style_tags, era_tags,
                          description, licences, vectors_provenance, metadata
                   FROM knowledge.samples WHERE id = %s""",
                (sample_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return SampleRecord(
            id=row[0],
            key=row[1],
            name=row[2],
            city=row[3],
            country=row[4],
            region=row[5],
            climate_zone=row[6],
            style_tags=tuple(row[7]),
            era_tags=tuple(row[8]),
            description=row[9],
            licences=tuple(row[10]),
            vectors_provenance=row[11],
            metadata=row[12],
        )

    def get_vectors(self, sample_id: str) -> SampleVectors | None:
        with self._conn.cursor() as cur:
            cur.execute(
                """SELECT f.feature_index_version, f.features, f.estimated_mask, f.version_stamp,
                          e.scores, e.description, e.confidence, e.version_stamp,
                          t.embedding::text, t.source_text
                   FROM knowledge.form_vectors f
                   JOIN knowledge.feel_vectors e USING (sample_id)
                   JOIN knowledge.text_embeddings t USING (sample_id)
                   WHERE f.sample_id = %s""",
                (sample_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        form = {
            "subject_id": sample_id,
            "features": [float(x) for x in row[1]],
            "feature_index_version": row[0],
            "version_stamp": row[3],
        }
        if row[2] is not None:
            form["estimated_mask"] = list(row[2])
        feel = {
            "subject_id": sample_id,
            "scores": row[4],
            "description": row[5],
            "confidence": float(row[6]),
            "version_stamp": row[7],
        }
        text = np.array([float(x) for x in row[8].strip("[]").split(",")])
        return SampleVectors(form=form, feel=feel, text=text, source_text=row[9])

    def count(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM knowledge.samples")
            row = cur.fetchone()
        return int(row[0]) if row else 0

    def list_ids(self, filters: Filters) -> list[str]:
        sql = f"SELECT s.id FROM knowledge.samples s WHERE {_FILTER_SQL} ORDER BY s.key"
        with self._conn.cursor() as cur:
            cur.execute(sql, filter_params(filters))
            return [str(r[0]) for r in cur.fetchall()]

    def nearest(
        self, kind: VectorKind, query: Vector, filters: Filters, k: int
    ) -> list[tuple[str, float]]:
        _check_dim(kind, query)
        params: dict[str, Any] = {"q": vector_literal(query), "k": k, **filter_params(filters)}
        with self._conn.cursor() as cur:
            cur.execute(nearest_sql(kind), params)
            return [(str(sid), float(sim)) for sid, sim in cur.fetchall()]

    def similarities(
        self, kind: VectorKind, query: Vector, sample_ids: Sequence[str]
    ) -> dict[str, float]:
        _check_dim(kind, query)
        if not sample_ids:
            return {}
        sql = (
            "SELECT sample_id, 1 - (embedding <=> %s::vector) FROM "
            f"{_TABLES[kind]} WHERE sample_id = ANY(%s)"
        )
        with self._conn.cursor() as cur:
            cur.execute(sql, (vector_literal(query), list(sample_ids)))
            return {str(sid): float(sim) for sid, sim in cur.fetchall()}

    def close(self) -> None:
        self._conn.close()


def open_store(database_url: str | None = None) -> VectorStore:
    """``PgVectorStore`` if ``database_url`` (or ``$DATABASE_URL``) is reachable, else in-memory."""
    url = database_url if database_url is not None else os.environ.get("DATABASE_URL")
    if url:
        try:
            return PgVectorStore.connect(url)
        except Exception as exc:  # psycopg.OperationalError and DSN errors
            log.warning("pgvector store unavailable (%s); falling back to in-memory store", exc)
    return InMemoryStore()
