"""RFC 6902 JSON Patch and RFC 6901 JSON Pointer (used for intent diffs and explain paths)."""

from __future__ import annotations

import copy
from typing import Any

from pingala_common.errors import PingalaError


class PatchError(PingalaError):
    def __init__(self, detail: str) -> None:
        super().__init__(
            "VALIDATION_FAILED",
            "That change couldn't be applied to the design intent. Check the parameter names "
            "and try again.",
            detail=detail,
        )


def split_pointer(pointer: str) -> list[str]:
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PatchError(f"JSON pointer must start with '/': {pointer!r}")
    return [p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/")]


def join_pointer(parts: list[str]) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _index(container: list[Any], token: str, *, allow_end: bool) -> int:
    if token == "-" and allow_end:
        return len(container)
    if not token.isdigit() or (token != "0" and token.startswith("0")):
        raise PatchError(f"invalid array index {token!r}")
    index = int(token)
    limit = len(container) if allow_end else len(container) - 1
    if index > limit:
        raise PatchError(f"array index {index} out of range")
    return index


def resolve(doc: Any, pointer: str) -> Any:
    """Return the value at ``pointer``; raises ``PatchError`` if absent."""
    node = doc
    for token in split_pointer(pointer):
        if isinstance(node, dict):
            if token not in node:
                raise PatchError(f"path {pointer!r} does not exist")
            node = node[token]
        elif isinstance(node, list):
            node = node[_index(node, token, allow_end=False)]
        else:
            raise PatchError(f"path {pointer!r} does not exist")
    return node


def _parent(doc: Any, pointer: str) -> tuple[Any, str]:
    parts = split_pointer(pointer)
    if not parts:
        raise PatchError("cannot modify the document root")
    parent = resolve(doc, join_pointer(parts[:-1]))
    if not isinstance(parent, dict | list):
        raise PatchError(f"parent of {pointer!r} is not a container")
    return parent, parts[-1]


def _add(doc: Any, pointer: str, value: Any) -> None:
    parent, token = _parent(doc, pointer)
    if isinstance(parent, list):
        parent.insert(_index(parent, token, allow_end=True), value)
    else:
        parent[token] = value


def _remove(doc: Any, pointer: str) -> Any:
    parent, token = _parent(doc, pointer)
    if isinstance(parent, list):
        return parent.pop(_index(parent, token, allow_end=False))
    if token not in parent:
        raise PatchError(f"path {pointer!r} does not exist")
    return parent.pop(token)


def _from(op: dict[str, Any], i: int) -> str:
    if "from" not in op:
        raise PatchError(f"operation {i} ({op['op']}) needs 'from'")
    return str(op["from"])


def apply_patch(doc: Any, patch: list[dict[str, Any]]) -> Any:
    """Apply ``patch`` to a deep copy of ``doc`` and return the result (atomic)."""
    result = copy.deepcopy(doc)
    for i, op in enumerate(patch):
        if not isinstance(op, dict) or "op" not in op or "path" not in op:
            raise PatchError(f"operation {i} needs 'op' and 'path'")
        kind, path = op["op"], op["path"]
        if kind in ("add", "replace", "test") and "value" not in op:
            raise PatchError(f"operation {i} ({kind}) needs 'value'")
        if kind == "add":
            _add(result, path, copy.deepcopy(op["value"]))
        elif kind == "remove":
            _remove(result, path)
        elif kind == "replace":
            _remove(result, path)
            _add(result, path, copy.deepcopy(op["value"]))
        elif kind == "move":
            _add(result, path, _remove(result, _from(op, i)))
        elif kind == "copy":
            _add(result, path, copy.deepcopy(resolve(result, _from(op, i))))
        elif kind == "test":
            if resolve(result, path) != op["value"]:
                raise PatchError(f"test failed at {path!r}")
        else:
            raise PatchError(f"unknown operation {kind!r}")
    return result
