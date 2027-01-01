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
