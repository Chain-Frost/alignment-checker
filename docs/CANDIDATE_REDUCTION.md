# Reducing a finite inventory

Call `candidate_reduction.reduce_candidates` with complete disjoint groups,
a project verifier and an independent full evaluator. Pin group membership,
objective directions, units and proof sources in the comparison snapshot.
The verifier must derive enclosures for **every** member including uncertainty
and all applicable price adjustments. A sample, surrogate prediction or
nominal rate is insufficient. Return False or provide empty bounds to force
full evaluation. Unsound proof callbacks can omit a real winner. Cross-check
against exhaustive runs whenever the grouping or proof changes.

Only an independently passing incumbent whose worst case dominates a group's
best case in every objective, strictly in at least one, can exclude it. A
witness remains valid if subsequently dominated. Retain the input catalogue
and returned evidence to audit exclusions. Unverified members have no
feasibility claim. Check unresolved rows before claiming completeness.

The synthetic test compares 10,004 rows with exhaustive evaluation. It retains
touching intervals and skips 10,000 full evaluations after four checks.
Membership validation uses linear space and time. Ranking can still take
quadratic time for mutually incomparable alternatives. No speed ratio implied.
