# Mandatory agent instructions

Read README and all linked engineering and development policies before work. Claim a numbered issue by commenting with scope, branch, dependencies and planned files. Inspect current main and open PRs; avoid overlapping edits. Shared contracts require architecture coordination (#2). Never implement an unapproved engineering limit.

- Work on a dedicated branch; no direct main commits, force pushes or unauthorised merges. Squash only. Require a PR with 0 required GitHub approvals, matching Ryan Tools. Document independent review in the PR. Batch related changes into one push.
- Follow the [merge-first workflow](docs/DEVELOPMENT.md#merge-first-workflow) for every agent. For coordinated work, squash merge each accepted workstream PR into the integration branch in dependency order, then squash merge the integration PR into the approved target. Standalone PRs go directly to the approved target. Use `foundation/governance` until #17 merges, then use `main`. A change of target grants no merge or publication authority.
- Retarget existing PRs before integration and revalidate the resulting diff. Never copy accepted work into another PR and close the original as superseded. Reserve closure without merge for abandoned or genuinely superseded work, with a recorded reason and links.
- Python 3.14 only; defer 3.15 until separately qualified; modern built-in generics, explicit public typing, strict Pyright, Ruff format (120 columns), NumPy-style scientific docstrings. Follow docs/DEVELOPMENT.md.
- Prefer NumPy/SciPy and established geospatial libraries; no unnecessary dependencies or duplicated Ryan specialist functionality. No pinned Ryan package versions.
- Keep deterministic numerical kernels separate from I/O, CLI, AI and optimisation. Validate finite values, units, CRS, vertical datum, chainage, geometry and coverage. Never silently fill missing evidence.
- Hard constraints cannot be traded for cost. Recheck feasibility independently after optimisation. Never label screening as certified design.
- Tests must include analytic controls, boundary/failure cases and relevant regression checks. Predeclare tolerances and report skips, failures and limitations. Never relax acceptance to make CI green.
- Do not commit proprietary project data, credentials or licensed standards. Cite edition/clause and authorised derived rules.
- AI may orchestrate and propose rules; engineers approve criteria. Never let AI invent engineering values or override validation.
- PRs must link issues, identify base/head, document assumptions, tests, independent review and native-validation gaps. Do not claim unperformed checks.

- Formation templates are first-class, versioned project inputs; follow docs/FORMATION.md. Never assume symmetric cut/fill or a single global cross section. Resolve zone and height rules explicitly and recheck full footprint.

- For shared contracts, check the ARC register and ARCH investigation issues under #2; submit an ADR and obtain independent review before dependent implementation. Proposed decisions are not accepted policy. Keep assessor independent of optimisation and native adapters; report unknown/unsupported cases explicitly.
