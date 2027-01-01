# Development and governance

Baseline policy adapted from Ryan Tools AGENTS.md and pyproject.toml (reviewed 2027-01-01). This is a new package, not a copy of legacy architecture.

## Required repository settings (#1)
Compare actual Ryan Tools settings before activation. Protect main: require pull requests, independent approval, resolved conversations and passing required checks on final revision; dismiss stale approvals or require latest-push approval; prohibit force pushes/deletion and routine bypass. Enable squash merges only, disable merge commits/rebase merges. Establish stable CI check names before requiring them. Verify settings through GitHub. Documentation is not enforcement. Do not merge implementation before protection is confirmed.

## Code and CI
Python 3.14 only; use 3.14 syntax. Defer Python 3.15 until separately qualified. Windows primary, Linux portable; no macOS requirement. Ruff format 120 columns, reviewed lint rules aligned with Ryan Tools where applicable, strict Pyright, pytest, NumPy docstrings with units/assumptions and meaningful examples. Prefer focused checks locally, full applicable CI on final PR head. PR-only fail-fast; inexpensive checks first. Collect coverage without arbitrary percentage gates until baseline; require tests for engineering contracts. Build wheel and test installed package outside checkout. No pinned Ryan versions; record resolved environment for reproducibility. Calendar version YY.M.D.N. Use Sustainable Use License 1.0 (SUL-1.0), matching Ryan Tools. Do not publish until release policy is approved.

## Safety and review
No implicit overwrite, destructive operations or network calls in numerical kernels. CLI owns process exit/log configuration; provide dry run and structured errors. Use Path.absolute for user paths unless physical identity is necessary. Validate schemas and units at boundaries. Preserve backwards compatibility once APIs are released. Review correctness, numerical stability, engineering assumptions, data safety and regression risk before style. Never bypass CI or weaken acceptance. Use independent review; native validation is a separate gate.

## Agent coordination
Claim issues, record branch and scope, agree shared interfaces first. Keep PRs small/coherent, batch pushes, link dependencies, report tests and gaps. Integration owner sequences merges. No direct main changes after initial empty-repository bootstrap. Do not merge without explicit user authority.
