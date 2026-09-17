"""M4 vector store and knowledge base.

- ``store``: ``InMemoryStore`` / ``PgVectorStore`` behind ``open_store``
- ``seed``: seed precedent library loader (``load_seed``)
- ``analysed``: analysed samples from the ingest pipeline (``load_analysed``)
- ``search``: hybrid ``search`` and weighted ``blend``
- ``migrate``: plain-SQL migrations for the ``knowledge`` schema
"""

from pingala_knowledge.analysed import default_library_dir, load_analysed
from pingala_knowledge.search import BlendError, blend, search
from pingala_knowledge.seed import load_library, load_seed, sample_id
from pingala_knowledge.store import (
    Filters,
    InMemoryStore,
    PgVectorStore,
    SampleRecord,
    SampleVectors,
    VectorStore,
    open_store,
)

__all__ = [
    "BlendError",
    "Filters",
    "InMemoryStore",
    "PgVectorStore",
    "SampleRecord",
    "SampleVectors",
    "VectorStore",
    "blend",
    "default_library_dir",
    "load_analysed",
    "load_library",
    "load_seed",
    "open_store",
    "sample_id",
    "search",
]
