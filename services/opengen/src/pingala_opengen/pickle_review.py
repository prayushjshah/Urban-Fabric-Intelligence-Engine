"""Static review of pickle checkpoints WITHOUT unpickling (no code from the file is executed).

Pickles run code on load: every ``GLOBAL``/``STACK_GLOBAL`` opcode imports a callable that ``REDUCE``
then calls. This module walks the opcode stream with :mod:`pickletools` only and reports:

- every imported global (``module.name``) and whether it is on the allow-list for plain tensors;
- embedded Python source strings (StyleGAN "persistent" classes carry their whole module source,
  which ``torch_utils.persistence`` ``exec``-s on unpickle) and a scan of that source for file,
  network, process and dynamic-code access;
- nested pickles (e.g. ``torch.storage._load_from_bytes`` payloads) are scanned recursively.

Usage (stdlib only; safe to run anywhere)::

    python -m pingala_opengen.pickle_review <file.pt|file.pkl> [--dump-src DIR] [--json OUT]
"""

from __future__ import annotations

import argparse
import io
import json
import pickletools
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

#: Globals a plain tensor checkpoint legitimately needs (the same set torch's weights_only allows).
TENSOR_SAFE = {
    "collections.OrderedDict",
    "torch._utils._rebuild_tensor_v2",
    "torch._utils._rebuild_parameter",
    "torch._utils._rebuild_parameter_with_state",
    "torch.FloatStorage",
    "torch.HalfStorage",
    "torch.LongStorage",
    "torch.IntStorage",
    "torch.BoolStorage",
    "torch.ByteStorage",
    "torch.DoubleStorage",
    "torch.BFloat16Storage",
    "torch.storage.UntypedStorage",
    "torch.float32",
    "torch.float16",
    "torch.int64",
    "numpy.core.multiarray._reconstruct",
    "numpy._core.multiarray._reconstruct",
    "numpy.ndarray",
    "numpy.dtype",
    "numpy.core.multiarray.scalar",
    "numpy._core.multiarray.scalar",
    "builtins.set",
    "builtins.frozenset",
    "builtins.slice",
    "builtins.complex",
}

#: Things that must never appear in a weights file or in network source.
RISKY_GLOBAL = re.compile(
    r"^(os|posix|nt|subprocess|builtins\.(eval|exec|compile|open|__import__|getattr)|sys|socket|"
    r"shutil|importlib|runpy|pty|ctypes|requests|urllib|http|webbrowser|pickle|marshal|code|"
    r"codeop|multiprocessing|asyncio|ftplib|smtplib|telnetlib|tempfile|glob|pathlib)(\.|$)"
)
RISKY_SOURCE = {
    "process": re.compile(r"\b(subprocess|os\.system|os\.popen|os\.exec\w*|os\.spawn\w*|pty\.)"),
    "network": re.compile(r"\b(socket|urllib|requests|http\.client|ftplib|smtplib|urlopen|open_url)\b"),
    "file_io": re.compile(r"(\bopen\(|\.write_text\(|\.write_bytes\(|os\.remove|os\.unlink|shutil\.|"
                          r"os\.makedirs|np\.save|torch\.save)"),
    "dynamic_code": re.compile(r"\b(eval\(|exec\(|compile\(|__import__\(|importlib\.|marshal\.|"
                               r"pickle\.loads?\()"),
    "environment": re.compile(r"\b(os\.environ|getenv\()"),
    "native_build": re.compile(r"\b(cpp_extension|custom_ops\.get_plugin|ctypes)\b"),
}


@dataclass
class Report:
    path: str
    container: str
    protocol: int | None = None
    opcodes: int = 0
    globals: dict[str, int] = field(default_factory=dict)
    sources: list[dict[str, object]] = field(default_factory=list)
    nested: list[dict[str, object]] = field(default_factory=list)
    reduce_calls: int = 0

    @property
    def unsafe_globals(self) -> list[str]:
        return sorted(g for g in self.globals if g not in TENSOR_SAFE)

    @property
    def risky_globals(self) -> list[str]:
        return sorted(g for g in self.globals if RISKY_GLOBAL.match(g))

    def to_json(self) -> dict[str, object]:
        return {
            "path": self.path,
            "container": self.container,
            "protocol": self.protocol,
            "opcodes": self.opcodes,
            "reduce_calls": self.reduce_calls,
            "globals": dict(sorted(self.globals.items())),
            "non_tensor_globals": self.unsafe_globals,
            "risky_globals": self.risky_globals,
            "embedded_sources": [
                {k: v for k, v in s.items() if k != "text"} for s in self.sources
            ],
            "nested": self.nested,
        }


def _pickle_streams(path: Path) -> tuple[str, list[tuple[str, bytes]]]:
    data = path.read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.endswith(".pkl")]
            return "torch-zip", [(n, z.read(n)) for n in names]
    return "raw-pickle", [(path.name, data)]


def _looks_like_source(s: str) -> bool:
    return len(s) > 200 and ("\nimport " in s or s.startswith("import ") or "\ndef " in s
                             or "\nclass " in s)


def scan_bytes(raw: bytes, report: Report, depth: int = 0, label: str = "") -> None:
    strings: list[object] = []  # rolling stack of recent string-ish values
    memo: dict[int, object] = {}
    last: object = None
    for op, arg, _pos in pickletools.genops(raw):
        report.opcodes += 1
        name = op.name
        if name == "PROTO" and depth == 0 and report.protocol is None:
            report.protocol = int(arg)  # type: ignore[arg-type]
        if name in ("SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE", "STRING",
                    "BINSTRING", "SHORT_BINSTRING"):
            last = arg
            strings.append(arg)
            if isinstance(arg, str) and _looks_like_source(arg):
                report.sources.append(_source_entry(arg, label))
        elif name in ("BINBYTES", "SHORT_BINBYTES", "BINBYTES8", "BYTEARRAY8"):
            last = arg
            b = bytes(arg)  # type: ignore[arg-type]
            if depth < 3 and (b[:2] == b"PK" or b[:1] == b"\x80"):
                nested = Report(path=f"{report.path}#nested{len(report.nested)}", container="bytes")
                try:
                    if b[:2] == b"PK":
                        with zipfile.ZipFile(io.BytesIO(b)) as z:
                            for n in z.namelist():
                                if n.endswith(".pkl"):
                                    scan_bytes(z.read(n), nested, depth + 1, n)
                    else:
                        scan_bytes(b, nested, depth + 1, "bytes")
                except Exception as e:  # noqa: BLE001 - legacy torch payloads are not all pickles
                    nested.nested.append({"note": f"not a pickle stream: {type(e).__name__}"})
                for g, n in nested.globals.items():
                    report.globals[g] = report.globals.get(g, 0) + n
                report.reduce_calls += nested.reduce_calls
                report.sources.extend(nested.sources)
                if len(report.nested) < 5:
                    report.nested.append({"bytes": len(b), "globals": sorted(nested.globals)})
        elif name in ("MEMOIZE",):
            memo[len(memo)] = last
        elif name in ("BINPUT", "LONG_BINPUT", "PUT"):
            memo[int(arg)] = last  # type: ignore[arg-type]
        elif name in ("BINGET", "LONG_BINGET", "GET"):
            last = memo.get(int(arg))  # type: ignore[arg-type]
            strings.append(last)
        elif name == "GLOBAL":
            mod, _, attr = str(arg).partition(" ")
            key = f"{mod}.{attr}"
            report.globals[key] = report.globals.get(key, 0) + 1
            last = key
        elif name == "STACK_GLOBAL":
            attr, mod = (strings[-1], strings[-2]) if len(strings) >= 2 else ("?", "?")
            key = f"{mod}.{attr}"
            report.globals[key] = report.globals.get(key, 0) + 1
            last = key
        elif name in ("REDUCE", "BUILD", "NEWOBJ", "NEWOBJ_EX", "INST", "OBJ"):
            if name == "REDUCE":
                report.reduce_calls += 1
        if len(strings) > 64:
            del strings[:-8]


def _source_entry(text: str, label: str) -> dict[str, object]:
    hits = {k: sorted(set(m.group(0) for m in rx.finditer(text))) for k, rx in RISKY_SOURCE.items()}
    imports = sorted(set(re.findall(r"^\s*(?:from\s+[\w.]+\s+)?import\s+[\w., ]+", text, re.MULTILINE)))
    classes = re.findall(r"^class\s+(\w+)", text, re.MULTILINE)
    return {
        "label": label,
        "chars": len(text),
        "imports": [i.strip() for i in imports],
        "classes": classes,
        "findings": {k: v for k, v in hits.items() if v},
        "text": text,
    }


def review(path: str | Path) -> Report:
    p = Path(path)
    container, streams = _pickle_streams(p)
    report = Report(path=str(p), container=container)
    for label, raw in streams:
        scan_bytes(raw, report, 0, label)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--dump-src", help="write each embedded source string to this folder")
    ap.add_argument("--json", help="write the report here")
    a = ap.parse_args()
    rep = review(a.file)
    if a.dump_src:
        out = Path(a.dump_src)
        out.mkdir(parents=True, exist_ok=True)
        seen: dict[str, int] = {}
        for s in rep.sources:
            text = str(s["text"])
            key = str(hash(text))
            if key in seen:
                continue
            seen[key] = len(seen)
            (out / f"embedded_{seen[key]:02d}.py").write_text(text, encoding="utf-8", newline="\n")
    data = rep.to_json()
    data["unique_embedded_sources"] = len({str(s["text"]) for s in rep.sources})
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(json.dumps({k: data[k] for k in ("container", "protocol", "opcodes", "reduce_calls",
                                           "non_tensor_globals", "risky_globals",
                                           "unique_embedded_sources")}, indent=1))


if __name__ == "__main__":
    main()
