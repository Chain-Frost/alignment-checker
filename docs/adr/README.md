# Architecture decision records (ADR)

An ADR is a bounded decision, not a general audit or implementation PR. Use one file per independently reversible decision, named `NNNN-short-title.md`. Reserve IDs in the corresponding ARCH issue before concurrent edits; no duplicate records. #2 is the integration owner and resolves conflicting proposals.

## Lifecycle

- Proposed: agent records evidence, alternatives and representative contracts. Not binding until accepted.
- Accepted: independent technical reviewer verifies evidence and consumers; maintainer accepts the decision in its reviewed PR. User approval required for engineering policy or irreversible commitments.
- Deferred / rejected: record rationale, triggering conditions and owner.
- Superseded: link successor and migration implications; preserve history.

Do not treat vendor documentation as proof of numerical agreement, interoperability or internal algorithm. Do not copy proprietary data, UI or code. Cite sources with product/version/date, confidence and scope; use synthetic fixtures. Record proposed tolerances before evaluating results and justify against actual method/data quality.

## Required acceptance checklist

1. Covers its ARC IDs and links existing implementation consumers; no duplicate implementation issue.
2. Defines typed input/output schemas, identifiers, units, CRS/datum, invariants, status/error semantics, ownership and dependency direction as applicable.
3. Compares at least two credible alternatives including defer/no change, and identifies tradeoffs, irreversible decisions and migration path.
4. Gives a worked example and counterexample with independently checkable expected results, measurable acceptance tests and tolerance rationale.
5. Identifies deferred functionality, uncertainties, required external/native acceptance, and operational performance/resource budget where relevant.
6. Independent review recorded, downstream owners consulted and conflicts resolved; status reflects actual acceptance.

Use [template](TEMPLATE.md). Decisions and qualification remain separate; keep changes on reviewed branches and squash-only when authorised.
