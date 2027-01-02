# LandXML 1.2 schema replay

The [Gate D wave 2 record](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8286563969)
reported five passing schema checks and recorded the schema and level export
hashes. This replay recovers the exact schema bytes and reconstructs the
historical validation procedure as an offline example. The original validation
script was unavailable.

On 2027-01-02, the [LandXML publisher's HTTP endpoint](http://www.landxml.org/schema/LandXML-1.2/LandXML-1.2.xsd)
returned 225,951 bytes. Their SHA-256 matched the original record,
`f4f732341970a923943f94592a3fde0838534515d564a699761e85420fad4d77`.
The HTTPS endpoint returned HTTP 503 to a HEAD request. The downloaded schema
was kept outside the repository. Its hash covers the unmodified bytes.

## Controls and observations

| Control | Source or mutation | XSD outcome |
|---|---|---|
| Branch-collision source | Corrected synthetic fixture with the reset at canonical 50 m | Accepted |
| Station edit export | Edit the ahead branch to a parabola, preserving the back branch and station equation | Accepted |
| Arc/parabola export | Tangent and circular arc with a parabolic profile | Accepted |
| Clothoid export | Euler transition over 20 m with a constant-grade profile | Accepted |
| Level native control export | Level 100 m tangent at 11 m with the repeated display station | Accepted |
| Missing required date | Remove the root date from the corrected source | Rejected as a missing required attribute |
| Invalid linear unit | Assign an undeclared metric linear unit in the corrected source | Rejected by the unit enumeration |
| Undeclared coordinate geometry | Insert an undeclared geometry element into the corrected source | Rejected by the content model |

For the three geometry exports, the reconstruction follows the fixture
parameters in [the #59 interchange tests](https://github.com/Chain-Frost/alignment-checker/blob/9ad6b875089ae12117c13918d6eb06cf93601e61/tests/test_interchange.py).
For an independent historical comparison, the same Linux environment ran
those three original tests from an archive of
[`9ad6b875089ae12117c13918d6eb06cf93601e61`](https://github.com/Chain-Frost/alignment-checker/commit/9ad6b875089ae12117c13918d6eb06cf93601e61),
capturing each writer result for schema validation. The archived input and
[archived level generator](https://github.com/Chain-Frost/alignment-checker/blob/9ad6b875089ae12117c13918d6eb06cf93601e61/examples/native_control.py)
were also validated. All five passed and matched the corresponding current
XML hashes in the [Linux receipt](landxml-xsd-linux.json). The level export
reproduced the hash independently recorded in the Gate D comment,
`4837518c771524c238c1946a216a85f71a3540e992d10b0f134720021135bb5d`.
The three intentionally invalid cases were added for this replay.

The saved receipt was generated at research checkout
`4908a70d30453cd594d2b6cd26a150373a40eb72` with the new runner present as
an uncommitted file. It records the executed runner hash, XML input and output
hashes, software versions and schema results.

## Corrected acceptance replay

The [version 3 Linux receipt](landxml-xsd-v3-linux.json) was reproduced with
the corrected runner at `02307abd3ec0eaabbd3023b5ae0fa8771fedfd12`. All
eight schema outcomes and diagnostics and all five archived positive hashes
matched. The version 2 receipt above remains a historical record. The
[Windows procedure](windows-replay.md) retains exact synthetic bytes for
independent checking with the same external schema.

## Verify a captured run

With the validator environment described below, use the extracted `landxml`
directory. For older artefacts, copy only the eight named XML controls into
a separate directory. The test report `additional.xml` is unrelated.
Keep the captured bytes unchanged, including line endings.

```sh
python -m examples.replay_landxml_xsd --schema /path/to/LandXML-1.2.xsd --controls-dir /path/to/landxml
```

The validator reads exactly the eight named XML files and rejects missing
or unexpected XML files. It never substitutes local exports. Version 4
records `input_mode` and checks the three negative mutations against their
[version 3 digests](landxml-xsd-v3-linux.json). A different mutation can
trigger the same diagnostic. Both the diagnostic and the bytes must match.

The [Windows capture](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148)
from run 53250088105 produced this [v4 receipt on Linux](landxml-xsd-v4-windows-capture.json).
All eight schema outcomes and the three negative hashes matched. The arc
failed historical identity, so the command returned 1. The environment
in this receipt describes the validator. The linked capture identifies
the system that generated the files.

## Regenerate local controls

Keep a permitted local copy of the exact schema. From the repository root, use
a dedicated Python 3.14 environment with the plan extra and lxml. Dependency
installation is a separate preparation step. The replay itself reads the local
schema and repository fixtures and emits the receipt on standard output.

```sh
python -m pip install -e ".[plan]" "lxml==6.2.1"
python -m examples.replay_landxml_xsd --schema /path/to/LandXML-1.2.xsd
```

The replay verifies the schema hash and the ordered manifest of all eight
control identities and expected validity flags before loading lxml. It returns
success only when all eight XSD outcomes and diagnostic types meet expectations
and the five historical exports and three negative mutations match their
respective SHA-256 digests. See the [generated v4 Linux receipt](landxml-xsd-v4-linux.json). A schema-valid substitution leaves a failed receipt with the
expected and observed hashes. An unverifiable schema or a changed manifest
exits before producing a receipt. Versions 3 and 4 identify the archived
revision, expected and observed libxml2 diagnostic types, and separate
`historical_hashes_match` and `schema_checks_match` flags.

Windows CPython 3.14.11 [CI on the pinned replay](https://github.com/Chain-Frost/alignment-checker/actions/runs/53239973471/job/164872863932)
observed the arc export digest
`2da51c4add3546ea60f148edab161b6c4e910600bafb4850ee990d7dc9c488c7`.
Replacing the archived arc end northing of `9.999999999999998` m with
`10.000000000000002` m in the Linux export exactly reproduces that digest.
The other four documents matched their archived bytes in the same job.
The Windows observation is a portability discrepancy. The historical gate
still requires the archived digest on every platform. A different platform
or library build should retain its own receipt and report hash and XSD
outcomes separately.

This evidence is limited to XML schema conformance for the listed synthetic
documents. Editable construction parts, station and geometry fidelity inside
12d Model, and formation quantities remain subject to the
[Windows native comparison](../NATIVE_VALIDATION.md) under
[#6](https://github.com/Chain-Frost/alignment-checker/issues/6),
[#8](https://github.com/Chain-Frost/alignment-checker/issues/8) and
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
