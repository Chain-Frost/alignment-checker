"""Compare rankings rendered by the archived 8 km report with Python.

Run from a source checkout with Python 3.14 and a sandbox-capable Chromium
executable. The archived report is verified before preparing a local replay page.
"""

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from decimal import ROUND_HALF_UP, Decimal
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict, cast

from examples.replay_historical_8km import ARCHIVE, verify_archive


class _Scenario(TypedDict):
    name: str
    preset_button: str | None
    floodplain_aud_per_m: int
    earthworks_aud_per_m3: int
    buffer_m: int


class _Crossing(TypedDict):
    area: Decimal


class _Route(TypedDict):
    name: str
    length: Decimal
    cut: int
    fill: int
    reserve: Decimal
    wet: Decimal
    offset: int
    crossings: list[_Crossing]


class _Rank(TypedDict):
    route: str
    eligible: bool
    displayed_cost_aud_millions: str


class _Ranking(TypedDict):
    applied_inputs: list[int]
    winner: str
    winner_displayed_cost: str
    north_south_displayed_break_even: str
    ranks: list[_Rank]


_SCENARIOS: tuple[_Scenario, ...] = (
    {
        "name": "default",
        "preset_button": "Reset",
        "floodplain_aud_per_m": 1000,
        "earthworks_aud_per_m3": 18,
        "buffer_m": 50,
    },
    {
        "name": "zero floodplain allowance",
        "preset_button": "Ignore floodplain cost",
        "floodplain_aud_per_m": 0,
        "earthworks_aud_per_m3": 18,
        "buffer_m": 50,
    },
    {
        "name": "higher floodplain allowance",
        "preset_button": "Expensive floodplain works",
        "floodplain_aud_per_m": 4000,
        "earthworks_aud_per_m3": 18,
        "buffer_m": 50,
    },
    {
        "name": "wider buffer",
        "preset_button": "Wider heritage buffer",
        "floodplain_aud_per_m": 1000,
        "earthworks_aud_per_m3": 18,
        "buffer_m": 200,
    },
    {
        "name": "slider maxima",
        "preset_button": None,
        "floodplain_aud_per_m": 7000,
        "earthworks_aud_per_m3": 65,
        "buffer_m": 400,
    },
)

# The harness reads the original DOM after exercising the original buttons and
# listeners. No price, eligibility, or ranking calculation is implemented here.
_CAPTURE = r"""
<script>
const replayResult = document.createElement("pre");
replayResult.id = "research-replay";
try {
    document.getElementById("showAll").click();
    const rankings = REPLAY_SCENARIOS.map(scenario => {
        const inputs = ["wet", "earth", "buffer"].map(id => document.getElementById(id));
        if (scenario.preset_button !== null) {
            [...document.querySelectorAll('#exercise button[onclick^="scenario("]')]
                .find(button => button.textContent === scenario.preset_button).click();
        } else {
            const values = [scenario.floodplain_aud_per_m, scenario.earthworks_aud_per_m3, scenario.buffer_m];
            inputs.forEach((input, index) => {
                input.value = values[index];
                input.dispatchEvent(new Event("input", {bubbles: true}));
            });
        }
        return {
            applied_inputs: inputs.map(input => Number(input.value)),
            winner: document.getElementById("best").textContent,
            winner_displayed_cost: document.getElementById("total").textContent,
            north_south_displayed_break_even: document.getElementById("swap").textContent,
            ranks: [...document.querySelectorAll("#ranking tr")].map(row => ({
                route: row.cells[0].textContent,
                eligible: !row.classList.contains("closed"),
                displayed_cost_aud_millions: row.cells[7].textContent,
            })),
        };
    });
    replayResult.textContent = JSON.stringify({rankings, user_agent: navigator.userAgent});
} catch (error) {
    replayResult.textContent = JSON.stringify({error: String(error)});
}
document.body.append(replayResult);
</script>
"""

# The verified archive is self-contained. Keep its inline scripts, styles and
# event handlers active while preventing network and other subresource requests.
_CSP = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
)


def _archived_routes() -> list[_Route]:
    data: object = json.loads((ARCHIVE / "original-options.json").read_text(encoding="utf-8"), parse_float=Decimal)
    # verify_archive confirms these immutable records and their HTML extraction.
    return cast("list[_Route]", data)


def _display_millions(amount: Decimal) -> str:
    # Chromium's toFixed rounds the binary64 number after division into millions.
    return str(Decimal.from_float(float(amount / 1_000_000)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _python_ranking(routes: list[_Route], scenario: _Scenario) -> _Ranking:
    floodplain = scenario["floodplain_aud_per_m"]
    earthworks = scenario["earthworks_aud_per_m3"]
    buffer = scenario["buffer_m"]
    bases = {
        route["name"]: (
            2_200 * route["length"]
            + earthworks * (route["cut"] + route["fill"])
            + 250_000 * len(route["crossings"])
            + 25_000 * sum(crossing["area"] for crossing in route["crossings"])
        )
        for route in routes
    }
    totals = {route["name"]: bases[route["name"]] + floodplain * route["wet"] for route in routes}
    # Python's stable sort preserves archive order for equal total costs.
    ranked = sorted(routes, key=lambda route: (route["reserve"] < buffer, totals[route["name"]]))
    winner = ranked[0]["name"]
    north = next(route for route in ranked if route["reserve"] >= buffer and route["offset"] > 0)
    # All northern routes have the same floodplain length. The least-cost north
    # undercuts the southern envelope once it undercuts every eligible south.
    swap = max(
        (bases[north["name"]] - bases[route["name"]]) / (route["wet"] - north["wet"])
        for route in routes
        if route["reserve"] >= buffer and route["offset"] < 0
    )
    return {
        "applied_inputs": [floodplain, earthworks, buffer],
        "winner": winner,
        "winner_displayed_cost": f"A${_display_millions(totals[winner])}M",
        "north_south_displayed_break_even": (
            f"A${int(swap.to_integral_value(rounding=ROUND_HALF_UP)):,}/m" if swap > 0 else "North at all rates"
        ),
        "ranks": [
            {
                "route": route["name"],
                "eligible": route["reserve"] >= buffer,
                "displayed_cost_aud_millions": (
                    _display_millions(totals[route["name"]]) if route["reserve"] >= buffer else "Excluded"
                ),
            }
            for route in ranked
        ],
    }


def _prepare_page(archived_html: str) -> str:
    capture = _CAPTURE.replace("REPLAY_SCENARIOS", json.dumps(_SCENARIOS))
    return archived_html.replace("<head>", "<head>" + _CSP, 1).replace("</body></html>", capture + "</body></html>", 1)


def _run_browser(browser: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603 - user selects the trusted executable explicitly
            [str(browser), *arguments],
            check=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"{browser.name} exited with status {exc.returncode}: {exc.stderr.strip()}") from exc
    return result.stdout


def _browser_rankings(browser: Path, archived_html: str, version: str | None) -> tuple[str, str, list[_Ranking]]:
    identifier = version if version is not None else _run_browser(browser, "--version").strip()
    full_version = re.search(r"\b(?:Chromium|Chrome)\b[^\r\n]*?\b(\d+)\.\d+\.\d+\.\d+\b", identifier, re.IGNORECASE)
    if full_version is None:
        raise RuntimeError(f"Unsupported Chromium version response: {identifier!r}")
    with TemporaryDirectory(prefix="alignment-browser-") as temporary:
        directory = Path(temporary)
        page = directory / "replay.html"
        page.write_text(_prepare_page(archived_html), encoding="utf-8")
        dom = _run_browser(
            browser,
            "--headless",
            "--disable-background-networking",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={directory / 'profile'}",
            "--dump-dom",
            page.as_uri(),
        )
    match = re.search(r'<pre id="research-replay">(.*?)</pre>', dom, re.DOTALL)
    if match is None:
        raise RuntimeError(f"{identifier} did not produce the replay DOM from the archived report")
    payload = cast("dict[str, object]", json.loads(unescape(match[1])))
    if "error" in payload:
        raise RuntimeError(f"The browser replay failed: {payload['error']}")
    rankings = cast("list[object] | None", payload.get("rankings"))
    user_agent = payload.get("user_agent")
    if not isinstance(rankings, list) or len(rankings) != len(_SCENARIOS) or not isinstance(user_agent, str):
        raise RuntimeError("The browser produced incomplete replay results")
    if f"HeadlessChrome/{full_version[1]}." not in user_agent:
        raise RuntimeError(f"Unexpected browser user agent for {identifier}: {user_agent!r}")
    return identifier, user_agent, cast("list[_Ranking]", rankings)


def replay(browser: Path, *, browser_version: str | None = None) -> dict[str, object]:
    """Run and compare the five-scenario ranking replay.

    Parameters
    ----------
    browser : Path
        Executable for sandbox-capable Chromium or Chrome with DOM dumping support.
    browser_version : str or None, default=None
        Product and full build version from the executable metadata when the GUI
        executable does not print its version to stdout.

    Returns
    -------
    dict[str, object]
        Source provenance, exact displayed results and per-scenario match counts.
    """
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError("The supported replay environment is Python 3.14 only")
    source_digests = verify_archive()
    routes = _archived_routes()
    html = (ARCHIVE / "Alignment-Screening.html").read_text(encoding="utf-8")
    identifier, user_agent, observed = _browser_rankings(browser.absolute(), html, browser_version)
    cases: list[dict[str, object]] = []
    matched_rows = 0
    all_fields_match = True
    for scenario, actual in zip(_SCENARIOS, observed, strict=True):
        expected = _python_ranking(routes, scenario)
        matches = sum(a == e for a, e in zip(actual["ranks"], expected["ranks"], strict=False))
        matched_rows += matches
        case_matches = actual == expected
        all_fields_match &= case_matches
        cases.append(
            {
                "scenario": scenario,
                "browser": actual,
                "python": expected,
                "matched_rows": matches,
                "all_fields_match": case_matches,
            }
        )
    comparison_count = len(_SCENARIOS) * len(routes)
    return {
        "schema_version": 1,
        "classification": "reconstructed_case_matrix_on_recovered_original_report",
        "browser": identifier,
        "browser_executable": browser.name,
        "browser_version_source": "executable_metadata" if browser_version is not None else "browser_version_command",
        "browser_user_agent": user_agent,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_sha256": source_digests,
        "cases_sha256": hashlib.sha256(json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "compared_rows": comparison_count,
        "matched_rows": matched_rows,
        "all_fields_match": all_fields_match,
        "cases": cases,
    }


def main() -> int:
    """Run the opt-in replay and write an exclusive JSON receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=Path, help="Path to Chromium or Chrome. Defaults to chromium on PATH.")
    parser.add_argument("--browser-version", help="Product and full build from the executable metadata, if needed")
    parser.add_argument("--output", type=Path, required=True, help="Path to a new JSON receipt")
    arguments = parser.parse_args()
    browser = cast("Path | None", arguments.browser)
    if browser is None:
        executable = shutil.which("chromium")
        if executable is None:
            parser.error("Chromium was not found on PATH. Supply a working Chromium executable with --browser.")
        browser = Path(executable)
    output = cast("Path", arguments.output)
    if output.exists():
        parser.error(f"The receipt already exists: {output}")
    try:
        report = replay(browser, browser_version=cast("str | None", arguments.browser_version))
        with output.open("x", encoding="utf-8", newline="\n") as receipt:
            json.dump(report, receipt, indent=2, allow_nan=False)
            receipt.write("\n")
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"Browser replay error: {exc}", file=sys.stderr)
        return 2
    return 0 if report["all_fields_match"] else 1


if __name__ == "__main__":
    sys.exit(main())
