"""One thread for the tree libraries, because on this machine more than one never returns.

Measured on the development workstation, 2026-09-25. The same fit,
``HistGradientBoostingRegressor(max_iter=60)`` on 6,625 rows x 75 columns:

===========================  ==========
``OMP_NUM_THREADS=1``          1.12 s
OpenMP threading left on     1642.33 s
===========================  ==========

A factor of 1,400. The same fit on synthetic data of the same shape takes 0.9 s single-threaded, so
it is not the data and it is not the model: two OpenMP runtimes are loaded in the same process
(Intel's shared libraries are on this machine's ``PATH`` alongside the one scikit-learn's wheels
bring), which on Windows spins instead of running.

The layer is not allowed to depend on an environment variable being set by hand, so the limit is
applied in code:

* :func:`single_threaded` — a context manager around every fit and predict, using ``threadpoolctl``
  when it is installed and falling back to the environment variables when it is not;
* :data:`DEFAULT_LIMIT` — one thread, overridable with ``PINGALA_SURROGATE_THREADS`` for anyone on a
  machine without the conflict who wants the speed back.

Losing the threads costs little here: the corpus is tens of thousands of rows, not millions, and
the whole bundle fits in about a minute. Training is also run in parallel across targets by the
caller if it ever needs to be.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

#: threads the tree libraries may use; 1 because of the OpenMP conflict described above
DEFAULT_LIMIT = 1
ENV_VAR = "PINGALA_SURROGATE_THREADS"
#: the environment variables the fallback sets, in case ``threadpoolctl`` is not installed
THREAD_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def limit() -> int:
    """How many threads to allow: :data:`DEFAULT_LIMIT`, or whatever the environment asks for."""
    raw = os.environ.get(ENV_VAR)
    if raw is None:
        return DEFAULT_LIMIT
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_LIMIT


@contextmanager
def single_threaded() -> Iterator[None]:
    """Run the block with the tree libraries limited to :func:`limit` threads."""
    threads = limit()
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        previous = {name: os.environ.get(name) for name in THREAD_VARS}
        for name in THREAD_VARS:
            os.environ[name] = str(threads)
        try:
            yield
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        return
    with threadpool_limits(limits=threads):
        yield


__all__ = ["DEFAULT_LIMIT", "ENV_VAR", "THREAD_VARS", "limit", "single_threaded"]
