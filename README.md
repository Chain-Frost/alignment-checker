# Alignment Checker

Python-first feasibility screening and optimisation for roads, rail and conveyors. Generate and assess geometrically feasible alternatives against terrain, environmental constraints, earthworks, waterways and cost; hand editable alignments to 12d for detailed design.

**Status:** foundation under review in draft PR #17. No engineering capability is qualified. Screening does not certify design compliance.

- [Agent instructions](AGENTS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Architecture considerations and investigation register](docs/ARCHITECTURE_REGISTER.md)
- [Commercial software feature evidence](docs/COMMERCIAL_FEATURES.md)
- [Architecture decision records](docs/adr/README.md)
- [Roadmap and work fronts](docs/ROADMAP.md)
- [Engineering assurance](docs/ENGINEERING_ASSURANCE.md)
- [Development and governance](docs/DEVELOPMENT.md)
- [Project workspace context](docs/PROJECT_CONTEXT.md)

Commercial benchmarks: Trimble Quantm, Softree Optimal, Autodesk InfraWorks, Bentley OpenRoads/OpenRail, 12d and specialist conveyor software. Evaluate using representative project data, not marketing claims. No licensed standards or confidential project data in this public repository.

Licence: [Sustainable Use License 1.0](LICENSE), matching Ryan Tools. Python 3.14 only; Windows primary, Linux supported for computation and agent development.

[Formation templates and zoned treatments](docs/FORMATION.md) are a core capability.

See [the proposed portable assessment types](docs/adr/0013-shared-contracts.md)
and [coordination issue #2](https://github.com/Chain-Frost/alignment-checker/issues/2)
for review status. Development packaging and CI are tracked under #1.

## Verify the foundation

From a checkout containing the package and tooling, use a clean Python 3.14
virtual environment. The following commands work on Windows and Linux.

```sh
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m pyright
python -m pytest --doctest-modules src tests
python -m build --wheel
```

The draft API can identify an engineering location before a geometry kernel is
available. At a station equation the display may read 110 m while the canonical
horizontal distance remains 60 m.

```python
from alignment_checker.contracts import EngineeringLocation, RevisionRef

line = RevisionRef("P", "road", "1")
frame = RevisionRef("P", "local", "2")
point = EngineeringLocation(line, frame, 60.0)
```

Construction checks the record shape and project identity. A project resolver
must still verify the assigned frame, alignment length and revision membership.
