# RFC 0020: Stated heights in metres, chamfered block corners, superblocks

| Field | Value |
|---|---|
| Status | Proposed (2026-09-22, for sign-off by the schema owner @Prayush; implemented) |
| Author(s) | Pingala engineering (for @Prayush) |
| Schema owner reviewer | @Prayush |
| Created | 2026-09-22 |
| Target UPS version | 1.11.0 (MINOR, additive; RFC-0019 took 1.10.0) |
| Implementation PR | `fix: user-stated values bind; named places drive form; editable Review` |

## 1. Motivation

The owner tested the live app and reported four failures (`docs/research/user-values-bind/README.md`).
Two of them need fields the schema does not have:

- **A maximum height stated in metres** ("max height 200 m") had nowhere to go: `BriefSignals`
  only carries `storeys_max`. The brief's cap was lost and the precedents' upper height
  (33 m for that brief) capped the design instead.
- **A named place's block form** ("like Barcelona"): the Eixample's measured form includes two
  things no intent parameter can say:
  - its **chamfered block corners** (the 45-degree cut at every street corner, about 20 m in the
    Eixample, a 4-5 m pan coupé in Haussmann's Paris), measured on the place's buildings;
  - **superblocks** (Barcelona's superilla: 3 × 3 blocks whose interior streets are calmed),
    which a brief or a chat edit can ask for ("Barcelona superblocks", "give me superblocks").

## 2. Proposed change (additive)

`brief.schema.json`, `BriefSignals`:

- `height_max_m` (number, 3-1000, optional): a maximum building height the brief states in
  metres. `storeys_max` stays for heights stated in storeys; when both are stated the lower
  binds. The intent writes it into `massing.height_max` with `user` provenance ("The brief caps
  buildings at 200 m.").

`design-intent.schema.json`:

- `blocks.corner_chamfer_m` (`ParamNumber`, m, 0-40, optional): the length of the 45-degree cut
  at each street corner of a block. The intent takes it from the precedents' measured block
  corners (`layer_stats` format 0.2: `block_corners.chamfer_share` and `chamfer_m`, measured on
  the library layers' buildings) when their corners are mostly cut; `data` provenance with a
  `layer_stats` data reference. Absent or 0 = square corners (every intent before 1.11.0).
- `network.superblock` (`ParamNumber`, count, 0-5, optional): the street grid is grouped into
  superblocks of this many blocks per side; the interior streets become calmed (pedestrian
  priority, no through traffic) and the perimeter streets carry the traffic. `user` provenance
  when the brief or an edit asks for superblocks (3 = the superilla model). Absent or 0 = none.

Both parameters are in the chat-edit catalogue (`edits.py`), as are `blocks.typology` and the
block sizes, so an edit such as "give me Barcelona superblocks" or "make these perimeter blocks
with courtyards" can set them.

## 3. Compatibility

MINOR bump 1.10.0 → 1.11.0. All three fields are optional; objects written before 1.11.0 stay
valid and mean what they meant (no stated metres, square corners, no superblocks). Kernels before
0.9.0 ignore the two intent fields.

## 4. Alternatives considered

- **Reading "200 m" into `storeys_max`** (200 / 3.2 = 62 storeys): lossy (198.4 m), and the
  provenance note would misquote the brief.
- **A typology per named place** (`typology_mix` from the typology dataset's per-area labels):
  the per-area labels are noisy for exactly the places the owner named (the Eixample is labelled
  37% terraces, 35% closed perimeter blocks), so the kernel's evidence (the place's name, its
  measured coverage, block size and courtyard share) chooses the typology instead. A chat edit or
  the Review screen can force one through `blocks.typology`.
