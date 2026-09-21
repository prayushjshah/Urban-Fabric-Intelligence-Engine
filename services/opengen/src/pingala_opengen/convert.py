"""Convert the downloaded Urban OpenGen checkpoints to safetensors + JSON config, safely.

Run ONLY in the isolated opengen venv, with a scrubbed environment (no repo ``.env``, no secrets)::

    python -m pingala_opengen.convert inpainter <latest.pt> <out_dir>
    python -m pingala_opengen.convert gan <network-snapshot.pkl> <stylegan3_clone> <out_dir>

Inpainter (``.pt``, a torch zip): ``torch.load(weights_only=True)`` only. If that fails the
conversion stops; there is no fallback to unrestricted unpickling.

GAN (``.pkl``, a plain pickle of StyleGAN "persistent" objects whose unpickling normally
``exec``-s module source stored in the file): we never let the file's code run. A restricted
unpickler resolves exactly five globals and refuses everything else:

- ``torch_utils.persistence._reconstruct_persistent_obj`` -> returns the metadata dict (no exec);
- ``dnnlib.util.EasyDict`` -> a plain dict subclass;
- ``torch.storage._load_from_bytes`` -> ``torch.load(..., weights_only=True)`` on the payload;
- ``torch._utils._rebuild_tensor_v2`` / ``_rebuild_parameter`` and a few numpy/collections
  constructors (the weights_only allow-list).

The network is then built from the reviewed NVIDIA clone (whose ``training/networks_stylegan2.py``
was verified byte-identical to the source embedded in the pickle, see ``pickle_review``), the
tensors are loaded with ``strict=True`` and written to safetensors. The runtime only ever loads the
safetensors afterwards.
"""

from __future__ import annotations

import hashlib
import io
import json
import pickle
import sys
from pathlib import Path
from typing import Any

import numpy as np


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _jsonable(x: Any) -> Any:
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_jsonable(v) for v in x]
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, str | int | float | bool) or x is None:
        return x
    try:
        import torch

        if isinstance(x, torch.Tensor):
            return {"tensor": list(x.shape)}
    except ImportError:  # pragma: no cover
        pass
    return repr(x)


# ---------------------------------------------------------------------------------------------
# inpainter


def convert_inpainter(pt: str | Path, out_dir: str | Path) -> dict[str, Any]:
    import torch
    from safetensors.torch import save_file

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    try:
        ck = torch.load(str(pt), weights_only=True, map_location="cpu")
    except Exception as e:
        raise SystemExit(
            f"weights_only load refused ({type(e).__name__}: {e}). Inspect with "
            "`python -m pingala_opengen.pickle_review`; no unsafe fallback is attempted."
        ) from e
    keys = sorted(ck)
    ema = {k: v.contiguous() for k, v in ck["ema"].items()}
    save_file(ema, str(out / "inpainter_ema.safetensors"), metadata={"source": Path(pt).name})
    config = {
        "model_id": "urban-opengen-inpainter",
        "source_file": Path(pt).name,
        "source_sha256": sha256(pt),
        "checkpoint_keys": keys,
        "unet": _jsonable(ck["unet"]),
        "lut": _jsonable(ck["lut"]),
        "cond_norm": _jsonable(ck["cond_norm"]),
        "args": _jsonable(ck.get("args", {})),
        "size": int(ck.get("size", 128)),
        "empty_height_byte": int(ck.get("empty_height_byte", 128)),
        "step": _jsonable(ck.get("step")),
        "holdout": _jsonable(ck.get("holdout")),
        "extra": {k: _jsonable(ck[k]) for k in keys if k not in
                  ("ema", "model", "opt", "unet", "lut", "cond_norm", "args", "size",
                   "empty_height_byte", "step", "holdout", "scaler")},
        "n_params": int(sum(v.numel() for v in ema.values())),
    }
    (out / "inpainter_config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    config["safetensors_sha256"] = sha256(out / "inpainter_ema.safetensors")
    (out / "inpainter_config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    return config


# ---------------------------------------------------------------------------------------------
# GAN


class _EasyDict(dict):  # stands in for dnnlib.util.EasyDict; no behaviour
    pass


class PersistentMeta(dict):
    """What ``_reconstruct_persistent_obj`` receives: type, version, module_src, class_name, state."""


class RestrictedUnpickler(pickle.Unpickler):
    def __init__(self, f: Any) -> None:
        super().__init__(f)
        import torch

        self._torch = torch

    def _load_from_bytes(self, b: bytes) -> Any:
        return self._torch.load(io.BytesIO(b), weights_only=True, map_location="cpu")

    def find_class(self, module: str, name: str) -> Any:
        torch = self._torch
        allowed: dict[tuple[str, str], Any] = {
            ("torch_utils.persistence", "_reconstruct_persistent_obj"): PersistentMeta,
            ("dnnlib.util", "EasyDict"): _EasyDict,
            ("torch.storage", "_load_from_bytes"): self._load_from_bytes,
            ("torch._utils", "_rebuild_tensor_v2"): torch._utils._rebuild_tensor_v2,
            ("torch._utils", "_rebuild_parameter"): torch._utils._rebuild_parameter,
            ("collections", "OrderedDict"): __import__("collections").OrderedDict,
            ("numpy", "dtype"): np.dtype,
            ("numpy._core.multiarray", "scalar"): np._core.multiarray.scalar,  # type: ignore[attr-defined]
            ("numpy.core.multiarray", "scalar"): np._core.multiarray.scalar,  # type: ignore[attr-defined]
        }
        if (module, name) not in allowed:
            raise pickle.UnpicklingError(f"refused global {module}.{name}")
        return allowed[(module, name)]


def _state_from_meta(meta: PersistentMeta, prefix: str = "") -> dict[str, Any]:
    """Flatten a persistent module tree (parameters + buffers) into a state_dict."""
    state = meta["state"]
    out: dict[str, Any] = {}
    for k, v in (state.get("_parameters") or {}).items():
        if v is not None:
            out[prefix + k] = v
    for k, v in (state.get("_buffers") or {}).items():
        if v is not None:
            out[prefix + k] = v
    for k, child in (state.get("_modules") or {}).items():
        if child is None:
            continue
        if not isinstance(child, PersistentMeta):
            raise TypeError(f"unexpected non-persistent submodule {prefix + k}: {type(child)}")
        out.update(_state_from_meta(child, prefix + k + "."))
    return out


def read_gan_pickle(pkl: str | Path) -> dict[str, Any]:
    with open(pkl, "rb") as fh:
        data = RestrictedUnpickler(fh).load()
    if not isinstance(data, dict) or not isinstance(data.get("G_ema"), PersistentMeta):
        raise ValueError("not a StyleGAN snapshot (no persistent G_ema)")
    return data


class EasyDict(dict):
    """Minimal stand-in for dnnlib.EasyDict (attribute access)."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as e:
            raise AttributeError(name) from e

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value

    def __delattr__(self, name: str) -> None:
        del self[name]


def _install_shims() -> None:
    """Stub ``dnnlib`` and ``pkg_resources`` so NVIDIA's ``dnnlib/util.py`` (URL download, file
    cache, ctypes, requests) is never imported: the networks only need ``dnnlib.EasyDict``."""
    import types

    if "dnnlib" not in sys.modules or not getattr(sys.modules["dnnlib"], "_pingala_stub", False):
        dn = types.ModuleType("dnnlib")
        util = types.ModuleType("dnnlib.util")
        util.EasyDict = EasyDict  # type: ignore[attr-defined]
        dn.EasyDict = EasyDict  # type: ignore[attr-defined]
        dn.util = util  # type: ignore[attr-defined]
        dn._pingala_stub = True  # type: ignore[attr-defined]
        sys.modules["dnnlib"] = dn
        sys.modules["dnnlib.util"] = util
    if "pkg_resources" not in sys.modules:
        pr = types.ModuleType("pkg_resources")

        def parse_version(v: str) -> tuple[int, ...]:
            nums = []
            for part in v.split("+")[0].split(".")[:3]:
                digits = "".join(ch for ch in part if ch.isdigit())
                nums.append(int(digits or 0))
            return tuple(nums)

        pr.parse_version = parse_version  # type: ignore[attr-defined]
        sys.modules["pkg_resources"] = pr


def _import_stylegan3(clone: str | Path) -> Any:
    clone = str(Path(clone).resolve())
    if clone not in sys.path:
        sys.path.insert(0, clone)
    _install_shims()
    from torch_utils.ops import (  # type: ignore[import-not-found]
        bias_act,
        filtered_lrelu,
        upfirdn2d,
    )

    # Never compile or load NVIDIA's native CUDA plugins: the reference PyTorch implementation is
    # used everywhere (also the deterministic path).
    for mod in (bias_act, upfirdn2d, filtered_lrelu):
        mod._init = lambda: False
    from training import networks_stylegan2  # type: ignore[import-not-found]

    return networks_stylegan2


def build_generator(clone: str | Path, init_args: list[Any], init_kwargs: dict[str, Any]) -> Any:
    nets = _import_stylegan3(clone)
    return nets.Generator(*init_args, **init_kwargs)


def convert_gan(pkl: str | Path, clone: str | Path, out_dir: str | Path) -> dict[str, Any]:
    import torch
    from safetensors.torch import save_file

    from pingala_opengen.pickle_review import review

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    # 1. static review again (cheap) and source identity against the clone
    rep = review(pkl)
    if rep.risky_globals:
        raise SystemExit(f"risky globals in pickle: {rep.risky_globals}")
    ref = (Path(clone) / "training" / "networks_stylegan2.py").read_text(encoding="utf-8")
    ref = ref.replace("\r\n", "\n")
    embedded = {str(s["text"]).replace("\r\n", "\n") for s in rep.sources}
    net_src = [s for s in embedded if "class Generator" in s]
    if not net_src or net_src[0] != ref:
        raise SystemExit("embedded network source differs from the reviewed clone: stop")
    # 2. restricted read (no exec)
    data = read_gan_pickle(pkl)
    meta = data["G_ema"]
    if meta["class_name"] != "Generator":
        raise SystemExit(f"unexpected class {meta['class_name']}")
    init_args = list(meta["state"].get("_init_args") or [])
    init_kwargs = dict(meta["state"].get("_init_kwargs") or {})
    init_kwargs = json.loads(json.dumps(_jsonable(init_kwargs)))
    sd = {k: v.detach().clone().contiguous() for k, v in _state_from_meta(meta).items()}
    # 3. rebuild from reviewed code and load strictly
    G = build_generator(clone, init_args, init_kwargs)
    missing, unexpected = G.load_state_dict(sd, strict=False)
    if missing or unexpected:
        raise SystemExit(f"state mismatch: missing {missing[:5]} unexpected {unexpected[:5]}")
    G.load_state_dict(sd, strict=True)
    save_file({k: v.float() if v.is_floating_point() else v for k, v in G.state_dict().items()},
              str(out / "gan_g_ema.safetensors"), metadata={"source": Path(pkl).name})
    tsk = data.get("training_set_kwargs") or {}
    config = {
        "model_id": "urban-opengen-gan-stylegan2ada",
        "source_file": Path(pkl).name,
        "source_sha256": sha256(pkl),
        "init_args": _jsonable(init_args),
        "init_kwargs": init_kwargs,
        "z_dim": int(G.z_dim),
        "c_dim": int(G.c_dim),
        "w_dim": int(G.w_dim),
        "img_resolution": int(G.img_resolution),
        "img_channels": int(G.img_channels),
        "training_set_kwargs": _jsonable(dict(tsk)),
        "n_params": int(sum(p.numel() for p in G.parameters())),
        "network_source": "NVlabs/stylegan3 training/networks_stylegan2.py (verified identical)",
        "top_level_keys": sorted(data),
    }
    config["safetensors_sha256"] = sha256(out / "gan_g_ema.safetensors")
    (out / "gan_config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    # sanity: a forward pass on CPU
    with torch.no_grad():
        z = torch.zeros(1, G.z_dim)
        c = torch.zeros(1, G.c_dim)
        if G.c_dim:
            c[0, 0] = 1
        img = G(z, c, noise_mode="const")
    config["forward_check"] = list(img.shape)
    (out / "gan_config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    return config


def main() -> None:
    from pingala_opengen.isolation import assert_clean_environment, scrub_environment

    removed = scrub_environment()  # before any checkpoint byte is parsed
    assert_clean_environment()
    print(f"environment scrubbed: {len(removed)} variables removed", file=sys.stderr)
    kind = sys.argv[1]
    if kind == "inpainter":
        cfg = convert_inpainter(sys.argv[2], sys.argv[3])
    elif kind == "gan":
        cfg = convert_gan(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        raise SystemExit("usage: convert inpainter <pt> <out> | gan <pkl> <stylegan3> <out>")
    print(json.dumps({k: v for k, v in cfg.items() if k not in ("lut",)}, indent=1)[:4000])


if __name__ == "__main__":
    main()
