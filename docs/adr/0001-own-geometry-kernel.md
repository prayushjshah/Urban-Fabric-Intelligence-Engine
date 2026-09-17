# ADR-0001: Own geometry kernel (no Rhino.Compute)

- Status: Accepted (2026-09-17, product owner)
- Context: Geometry generation must be deterministic, self-hosted and scalable to 200 concurrent jobs.
- Decision: Build `libs/kernel` on Shapely/GEOS, OpenCascade (OCP) and CGAL (nanobind C++ extensions).
  Rhino.Compute and other hosted geometry services are not used. rhino3dm is used only as a file writer.
- Consequences: Computational-design team owns the kernel; determinism is testable end-to-end;
  no Rhino licence dependency at runtime.
