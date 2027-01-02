# Windows 12d Model verification handoff

Scope is [editable exchange #6](https://github.com/Chain-Frost/alignment-checker/issues/6)
and [formation #8](https://github.com/Chain-Frost/alignment-checker/issues/8).
Record the comparison under [qualification #14](https://github.com/Chain-Frost/alignment-checker/issues/14).
Use the tested revision of the approved target in the [merge-first workflow](DEVELOPMENT.md#merge-first-workflow).
Record its full SHA and the tested version of each fixture. Read AGENTS.md,
[interchange](INTERCHANGE.md), [sections](SECTIONS.md),
[earthworks](EARTHWORKS.md) and [the verification matrix](adr/0006-verification-controls.md).
Claim the native scope on #6 and #8 before making changes.

## Prepare the comparison

Use an authorised Windows installation and a clean synthetic project.
Record 12d Model build, licensed modules, locale, axis and unit settings,
coordinate system, vertical datum and import and export options. Declare the
engineering comparison tolerances and rationale before collecting results.
If a tolerance has no approval, report raw deltas and leave acceptance open.
Require exact part identity or an explicit crosswalk, station branch membership,
material state, units and topology. A portable test tolerance is not a survey
or native acceptance limit.

From a clean checkout with a fresh Python 3.14 environment, run the following
in PowerShell. The last command writes to a new directory beneath the current
directory. Run it outside the checkout if native evidence must remain local.

```powershell
python -m pip install -e ".[dev]"
python -m pytest tests/test_corridor.py tests/test_interchange.py tests/test_sections.py tests/test_earthworks.py
$generator = (Resolve-Path examples/native_control.py).Path
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
Set-Location $work.FullName
python $generator
Get-FileHash native-control/road.xml -Algorithm SHA256
```

Keep control.json with the file. The hash binds the intended XML bytes. Never
import in a production model. Preserve the import logs including ignored fields.
A rejected file or a graphical polyline is an observation to record.

## Required observations

1. Load road.xml through the appropriate LandXML workflow. Inspect the actual
   editable plan and vertical parts, their IDs, the 100 m ground length and
   level 11 m subgrade, local east/north coordinates and local vertical datum.
   The station equation at 50 m resets the label to 40. Label 45 must identify
   independent points (45, 0, 11) and (55, 0, 11) in metres.
2. Separately use tests/data/interchange/branch-collision.xml for the sloping
   profile. Follow the [ADR 0005](adr/0005-interchange.md) edit control.
   The first point stays at 10.9 m and the second changes from 11.1 to
   11.125 m with grade 0.03. In an independent copy, edit the plan by a
   rigid +2 m north translation of both endpoints. Check northings, unchanged
   station equation, length, levels and grades. Regenerate and re-export after
   each separate edit. Compare construction parts as well as solved geometry.
3. Export a permitted native Super Alignment from that build. Record its
   actual container and version. Compare the HIP/VIP subset against
   tests/data/interchange/parts.12dxml. That fixture is a fragment, never
   a standalone archive. Do not strip unknown fields to obtain a pass.
   Check native part type, order, parameter values, units, transition type,
   station origin, unchanged controls and re-export lineage. Unsupported
   station equations stay blocked for this fragment profile.
4. In the level control use a flat elevation 10 m terrain, horizontal
   platform 2 m each side, 2H:1V fill batters, 0.25 m vertical placed layer
   above subgrade across the platform. Inspect daylight at ±4 m and section
   fill of 6 m². Between canonical 45 and 55 m expect 60 m³ gross fill,
   zero cut, 10 m³ separate placed material and 80 m² plan footprint.
   Compare independent section vertices, polygon areas and interval quantities.
   Include mixed cut/fill, a bench and drain, an exact height/zone boundary
   and missing terrain using tests/test_sections.py. Record any differences
   in first-hit policy, reference surface, interpolation and ownership.
5. For snippets obtain a permitted plain synthetic source, exact version,
   format specification and independent native result. Check explicit units,
   attachments and parameter substitutions using the mapping register in
   INTERCHANGE.md. Keep protected material, code execution and unknown
   modifiers outside the importer. If permission or grammar is missing,
   record what is missing and do not claim support.

## Report

Keep licensed inputs and raw native output private. Post sanitised case IDs,
build, source digests, declared tolerances, expected and observed results,
maximum discrepancies, unresolved losses, failures and reproduction steps on
#6, #8 and #14. Commit only permitted synthetic regression fixtures, tests and
documentation on issue-specific branches from the verified target.
Follow the merge-first workflow for independent review and Windows/Linux
checks. Obtain explicit merge authority. Keep publication paused and
leave issues open while acceptance criteria remain unresolved.
