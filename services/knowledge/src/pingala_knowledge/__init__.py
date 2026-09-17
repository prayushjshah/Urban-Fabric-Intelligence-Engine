"""M4 vector store and knowledge base.

- ``store``: ``InMemoryStore`` / ``PgVectorStore`` behind ``open_store``
- ``seed``: seed precedent library loader (``load_seed``)
- ``search``: hybrid ``search`` and weighted ``blend``
- ``migrate``: plain-SQL migrations for the ``knowledge`` schema
"""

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
    "load_library",
    "load_seed",
    "open_store",
    "sample_id",
    "search",
]
