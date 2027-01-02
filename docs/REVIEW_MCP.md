# Query a screening review over MCP stdio

Install the review and MCP dependencies in a Python 3.14 environment.

```sh
python -m pip install ".[mcp]"
```

Configure an MCP client to launch the following command through its stdio transport. Use the absolute path to the Python interpreter in that environment in the client's configuration.

```sh
python -m alignment_checker.review_mcp
```

The demo compares regional terrain and the original profile against refined terrain and a lowered profile on a 3 km window of a 60 km synthetic road. Add `--fixed` to hold the profile fixed and compare terrain revisions alone.

To serve your own review, create a launcher in Python that constructs an authorised `alignment_checker.review.Review` before calling `serve_review(review)` from `alignment_checker.review_mcp`. Configure the client to launch that script. Keep the launcher's diagnostics on stderr because stdout carries MCP messages. Each server process serves one supplied review until the client closes the connection.

| Tool | Arguments | Result |
|---|---|---|
| `review_discovery` | None | Review name, frame revision, CRS, vertical datum, units, physical level, station window, context and sample counts. |
| `review_comparison` | None | Selected sample count, unknown ground counts per alignment, paired evidence count, and minimum and maximum signed depth change. |
| `review_profile` | `offset=0`, `limit=50`, `include_context=false` | Sampled design and ground levels, signed depths, depth changes and reasons for missing ground. Up to 100 rows per call. |
| `review_section` | `s_m`, `offset=0`, `limit=50` | Baseline and option native coordinates, design levels and sampled pairs of lateral offset and ground elevation. Up to 100 pairs per alignment per call. |
| `review_critical` | `limit=5` | Up to 20 selected rows ranked by absolute known depth change. Ties retain station order. |
| `review_provenance` | `s_m` | Revision-qualified alignment and terrain identifiers, terrain resolution and ground support at one sample. |
| `review_desktop_navigation` | `s_m`, `action="select"` | A bounded JSON request for one exact sample. Paste the result's `navigation` object into the [QGIS review dock](DESKTOP.md). Use `"zoom"` to also frame the pair. |

`s_m` is the exact sampled baseline chainage in horizontal ground metres. Each option sample retains its own chainage. Section offsets are signed metres relative to each alignment's native axis, positive left. Within the profile and section tools, pass `next_offset` back as `offset` with the same query to advance a page. A null `next_offset` marks the last page.

Depth is design elevation minus ground elevation, so positive values indicate fill. Depth change is option depth minus baseline depth. The comparison and ranking use the selected window, including its endpoints. Missing ground has null elevation and depth, and a depth change requires both depths. Section offsets with missing elevation carry null values. Between-sample chainages return a tool error.

The connection exposes only these queries against the supplied review. All returned values are screening samples. Engineering approval and continuous coverage require independent evidence.

Run the stdio integration tests from a checkout with the review, MCP and test dependencies installed.

```sh
python -m pytest tests/test_review_mcp.py
```
