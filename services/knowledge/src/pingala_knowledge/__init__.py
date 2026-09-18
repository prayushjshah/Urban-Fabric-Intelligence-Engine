"""M4 vector store and knowledge base.

- ``store``: ``InMemoryStore`` / ``PgVectorStore`` behind ``open_store``
- ``seed``: seed precedent library loader (``load_seed``)
- ``analysed``: analysed samples from the ingest pipeline (``load_analysed``)
- ``search``: hybrid ``search`` (UPS ``PrecedentMatch``), ``search_result`` and weighted ``blend``
- ``headline``: compact precedent headlines precomputed at index time
- ``migrate``: plain-SQL migrations for the ``knowledge`` schema
"""

from pingala_knowledge.analysed import default_library_dir, load_analysed
from pingala_knowledge.search import BlendError, SearchError, blend, search, search_result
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
    "SearchError",
    "VectorStore",
    "blend",
    "default_library_dir",
    "load_analysed",
    "load_library",
    "load_seed",
    "open_store",
    "sample_id",
    "search",
    "search_result",
]
