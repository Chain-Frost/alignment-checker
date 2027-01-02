# Development and governance

Baseline policy adapted from Ryan Tools AGENTS.md and pyproject.toml (reviewed 2027-01-01). This is a new package, not a copy of legacy architecture.

## Required repository settings (#1)
Protect `main` with mandatory pull requests and **0 required GitHub approvals** (`required_approving_review_count: 0`), matching Ryan Tools. Leave stale approval dismissal and latest-push approval disabled. Record independent review findings in the PR before merging.

Require resolved conversations and passing checks on the final revision. Block force pushes and branch deletion. Allow no routine bypass. Enable squash merges only and disable merge commits and rebase merges. Establish stable CI check names before requiring them. Verify the effective rules on `main` through GitHub before merging implementation.

## Code and CI
Python 3.14 only; use 3.14 syntax. Defer Python 3.15 until separately qualified. Windows primary, Linux portable; no macOS requirement. Ruff format 120 columns, reviewed lint rules aligned with Ryan Tools where applicable, strict Pyright, pytest, NumPy docstrings with units/assumptions and meaningful examples. Prefer focused checks locally, full applicable CI on final PR head. PR-only fail-fast; inexpensive checks first. Collect coverage without arbitrary percentage gates until baseline; require tests for engineering contracts. Build wheel and test installed package outside checkout. No pinned Ryan versions; record resolved environment for reproducibility. Calendar version YY.M.D.N. Use Sustainable Use License 1.0 (SUL-1.0), matching Ryan Tools. Do not publish until release policy is approved.

## Safety and review
No implicit overwrite, destructive operations or network calls in numerical kernels. CLI owns process exit/log configuration; provide dry run and structured errors. Use Path.absolute for user paths unless physical identity is necessary. Validate schemas and units at boundaries. Preserve backwards compatibility once APIs are released. Review correctness, numerical stability, engineering assumptions, data safety and regression risk before style. Never bypass CI or weaken acceptance. Use independent review; native validation is a separate gate.

## Agent coordination
Claim issues, record branch and scope, agree shared interfaces first. Keep PRs small/coherent, batch pushes, link dependencies, report tests and gaps. Integration owner sequences merges. No direct main changes after initial empty-repository bootstrap. Do not merge without explicit user authority.

### Merge-first workflow

All agents follow this process. The integration owner records the target, component PRs and
dependency order on the coordinating issue. Use `foundation/governance` until #17 merges.
After that squash, branch from the updated `main` and target it for standalone
and integration PRs. Authority to merge a dependent PR applies only to its
approved target. Keep publication paused pending separate authorisation.

1. **Choose the route.** For multiple workstreams, create an integration branch from
   the current approved target. Open each workstream PR against that integration
   branch. A standalone change needs only one PR against the approved target.
2. **Preserve existing PRs.** Retarget open workstream PRs to the integration branch
   before incorporating their changes. Check the new diff, dependencies and review
   threads. For stacked work, reconcile the next branch after each squash so it
   contains only its outstanding changes. Resolve conflicts without force pushes.
3. **Validate each PR.** Mark a completed draft ready for review. Verify the base
   and head, document independent review and fixes, resolve conversations and require
   applicable checks to pass on the final revision. Recheck the combined diff and
   affected tests when the base advances. Record outstanding native checks on linked
   issues and respect any acceptance gates. Confirm merge authority for the target.
4. **Merge in order.** Squash merge each accepted workstream PR into the integration
   branch through GitHub. Verify GitHub reports it merged and record the resulting
   commit in the integration PR or coordinating issue. Never copy or cherry-pick
   accepted changes into a replacement PR merely to close the original.
5. **Deliver the combined change.** Link the component PRs and their squash commits
   in the integration PR. Confirm every accepted component is merged, validate the
   combined result against the latest target and apply the same review and CI gates.
   Squash merge the integration PR into the approved target and verify the resulting
   commit and PR status.

Close a PR without merging only when the work is abandoned or genuinely superseded.
Explain the decision on the original PR, identify any outstanding work and link the
coordinating issue and any replacement. A conflict, stale base or convenient way to
bundle completed work is insufficient reason to close. If accepted changes already
landed elsewhere, document the actual delivery commit and avoid a duplicate merge.
