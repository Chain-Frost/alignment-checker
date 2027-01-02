# Browser ranking replay for the archived 8 km study

Chromium Headless Shell 156.0.8078.159 and Python 3.14.11 agreed on all 75 ranked
rows across the five scenarios below. They also agreed on the applied slider
values, winner, displayed winning cost and displayed north–south break-even in
each scenario. A second Linux run produced a byte-identical receipt.
[Linux receipt](browser-rankings-linux.json)

The [initial recovery note](https://github.com/Chain-Frost/alignment-checker/blob/f15bf1d3e5cbef9e986554055e2ead528fd51169/docs/research/historical-demo.md)
reported that 75 JavaScript ranking comparisons agreed with Python and that full
browser verification had been unavailable. The recovered HTML, Python listings
and candidate records contain the four preset rate combinations but supply no
original comparison matrix, harness or per-comparison results. This new matrix
uses all four archived presets and adds a slider-boundary case. The historical
comparison count and this replay's count coincide. The historical matrix and
exact comparison procedure remain unknown.

| Scenario | Additional floodplain works (AUD/m) | Gross earthworks (AUD/m³) | Heritage buffer (m) | Eligible routes | Winner | Winner (AUD million) | Displayed break-even (AUD/m) |
|---|---:|---:|---:|---:|---|---:|---:|
| Archived Reset preset | 1,000 | 18 | 50 | 10 | S350 | 19.524 | 1,990 |
| Archived Ignore floodplain cost preset | 0 | 18 | 50 | 10 | S350 | 19.010 | 1,990 |
| Archived Expensive floodplain works preset | 4,000 | 18 | 50 | 10 | N350 | 20.475 | 1,990 |
| Archived Wider heritage buffer preset | 1,000 | 18 | 200 | 6 | S600 | 20.010 | 1,436 |
| New case at all three slider maxima | 7,000 | 65 | 400 | 4 | N750 | 24.386 | 3,681 |

The runner verifies the immutable HTML and the three extracted files. It creates
a temporary local copy of the HTML, with a Content Security Policy that allows
the archive's inline code and blocks external resources. The capture script
opens the original full ranking, clicks the original preset buttons, dispatches
input events for the new case and reads the DOM. Chromium runs with its sandbox
and a temporary browser profile. The original scripts, original input data and
archived files retain their bytes. [Archive manifest](archive/8km/manifest.json)

Python computes the costs independently from the archived candidate records,
the report's unit rates and the chosen inputs. It sorts eligible routes by
unrounded cost, followed by ineligible routes ordered by their hypothetical
cost. It calculates the crossing point of the northern and southern cost
curves. Each corresponding browser and Python row must match exactly in route
name, position, eligibility and displayed price or exclusion. Eligible prices
are compared at the report's display precision of AUD 0.001 million. The
break-even summary is compared at its display precision of AUD 1/m. The replay
exercises the report's ranking and presentation on synthetic inputs.
[Windows Chrome](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148)
matched all 75 rows, five summaries and the Linux case digest.
Native commercial acceptance remains separate.

## Repeat the browser check

Run from the repository root with Python 3.14 and Chromium or Chrome with
headless DOM dump support. The replay uses the standard library and expects a
new output filename. The saved run used Debian's `chromium-headless-shell` on
Linux against the checkout based on `4908a70d30453cd594d2b6cd26a150373a40eb72`,
with the new runner fingerprinted in the receipt.

```sh
python -m examples.replay_browser_rankings \
  --browser /path/to/chromium-headless-shell --output browser-rankings-replay.json
```

On Windows, obtain the full product version from the installed executable if its
`--version` command does not print to stdout. The runner also checks the major
version reported by the browser itself. This PowerShell invocation targets the
standard machine-wide Chrome installation.

```powershell
$chrome = Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
$version = (Get-Item -LiteralPath $chrome).VersionInfo.ProductVersion
python -m examples.replay_browser_rankings --browser $chrome `
  --browser-version "Google Chrome $version" --output browser-rankings-windows.json
```

The runner exits `0` when all fields agree, `1` when a comparison disagrees and
`2` when the browser, archive or output cannot be used. The receipt preserves
both sets of observations and records the SHA-256 of the source archive, the
runner and the case results. For the case digest, JSON object keys are sorted,
commas and colons have no surrounding whitespace and the result is encoded as
UTF-8. The Linux case digest is
`7231bc2d9008946d965c63b8d40d59495929b8bcaa29e915e72b452ec1d5b1a5`.
[Replay runner](../../examples/replay_browser_rankings.py)
