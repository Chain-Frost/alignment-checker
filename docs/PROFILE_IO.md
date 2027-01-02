# Read-only profile requests

The Python 3.14 base installation supports one stateless operation. Use
[the synthetic request](../examples/profile.json) from the repository root.
These commands use standard input redirection in Windows Command Prompt or Bash.

```shell
python -m alignment_checker schema --operation profile
python -m alignment_checker plan < examples/profile.json
python -m alignment_checker sample < examples/profile.json
```

For PowerShell, preserve the exact input bytes with
`cmd /c "python -m alignment_checker sample < examples/profile.json"`.
For embedded use import `profile_report` from `alignment_checker.profile_io`
and pass UTF-8 bytes with an explicit `dry_run` flag. The SHA-256 digest
covers the original bytes including line endings. Archive the request together
with its response and the installed package version. No network access,
solver invocation, output path or native executable is supported.

Schema version 1 names a project, snapshot, scenario, alignment, ground
frame and level revision. Use a distinct entity per role. The caller owns
resolution of those references and the vertical datum. Distances are
canonical ground metres. Elevations are metres on the stated datum.
Grade is dz/ds. Omit end_grade for a grade line or supply it for a parabola.
Supply both join tolerances. Grade breaks and reference transformations
are outside this input subset. A declared frame does not transform a survey.

The crest example gives 10.5 m at 50 m. At 100 m the incoming and outgoing
elevations are both 10 m, with grade rates −0.0004 and 0 per metre.
Responses preserve request order and approach. Sampling provides geometry
only. It makes no feasibility or design decision.

The two schema documents describe structural requirements. The reader
also rejects duplicate keys, unsupported versions, untrimmed identifiers,
invalid numeric ranges, invalid joins, and unavailable endpoint approaches.
Send one UTF-8 JSON object of at most 1 MiB, up to 4096 elements and
4096 queries, with at most 128 characters per identifier. The response
limit is 4 MiB including the newline. These transport bounds belong to
this operation only. A failed operation returns a short diagnostic
without partial samples. Exit codes are 0 for delivery, 2 for invalid
commands or requests including size limits, and 3 for input I/O errors.

`run --dry-run` is equivalent to `plan`. Neither samples the queries.
The plan checks structure and query domains. Sampling can still fail
on derived numerical range or encoded response size. Durable runs,
file publication, recovery, exports and project-wide manifests remain
under #15. This command does not write project files.
