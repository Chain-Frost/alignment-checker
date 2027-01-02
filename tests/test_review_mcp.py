"""Verify alignment review tools over a real MCP stdio connection."""

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from mcp.client import Client


async def _query(client: Client, name: str, arguments: dict[str, object] | None = None) -> dict[str, object]:
    result = await client.call_tool(name, arguments)
    assert not result.is_error, result.content
    data: dict[str, object] | None = result.structured_content
    assert data is not None
    assert data["evidence"] == "screening_samples"
    return data


def test_review_mcp_stdio_demo() -> None:
    """Discover, query and check analytic values from the 60 km synthetic road."""
    pytest.importorskip("mcp.server.mcpserver", exc_type=ImportError)
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    async def verify() -> None:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "alignment_checker.review_mcp"],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        async with Client(server, read_timeout_seconds=10) as client:
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == {
                "review_discovery",
                "review_comparison",
                "review_profile",
                "review_section",
                "review_critical",
                "review_provenance",
                "review_desktop_navigation",
            }
            for tool in tools:
                assert tool.annotations is not None
                assert tool.annotations.read_only_hint
                assert tool.annotations.open_world_hint is False
                assert tool.output_schema is not None
            assert not (await client.list_resources()).resources
            assert not (await client.list_resource_templates()).resource_templates
            assert not (await client.list_prompts()).prompts

            discovery = await _query(client, "review_discovery")
            assert (discovery["start_m"], discovery["end_m"], discovery["context_m"]) == (24000, 27000, 500)
            assert (discovery["sample_count"], discovery["selected_sample_count"]) == (41, 31)
            assert discovery["physical_level"] == "subgrade / axis / demo/levels/1"
            comparison = await _query(client, "review_comparison")
            assert comparison == {
                "evidence": "screening_samples",
                "samples": 31,
                "baseline_unknown": 0,
                "option_unknown": 0,
                "paired_known": 31,
                "min_delta_m": -5,
                "max_delta_m": 0,
            }

            # Coarse ground at 25.5 km is 94 m. Survey adds 2 m, and the option drops the design by 3 m.
            profile = await _query(client, "review_profile", {"offset": 15, "limit": 1})
            expected_row = {
                "s_m": 25500,
                "option_s_m": 25500,
                "baseline_design_m": 105,
                "option_design_m": 102,
                "baseline_ground_m": 94,
                "option_ground_m": 96,
                "baseline_depth_m": 11,
                "option_depth_m": 6,
                "delta_m": -5,
                "baseline_reason": None,
                "option_reason": None,
            }
            assert profile["rows"] == [expected_row]
            assert profile["next_offset"] == 16
            assert (await _query(client, "review_critical", {"limit": 1}))["rows"] == [expected_row]
            context = await _query(client, "review_profile", {"include_context": True, "offset": 40, "limit": 1})
            assert context["total_rows"] == 41
            assert context["next_offset"] is None

            section = await _query(client, "review_section", {"s_m": 25500, "offset": 5, "limit": 1})
            assert section["baseline"] == {
                "s_m": 25500,
                "east_m": 25500,
                "north_m": 0,
                "design_m": 105,
                "offsets": [[0, 94]],
                "total_offsets": 11,
            }
            assert section["next_offset"] == 6
            provenance = await _query(client, "review_provenance", {"s_m": 25500})
            assert provenance["frame"] == discovery["frame"]
            assert provenance["option"] == {
                "alignment": "demo/road/B",
                "terrain_source": "demo/survey/1",
                "terrain_resolution_m": 10,
                "ground_known": True,
                "reason": None,
            }

            navigation = await _query(client, "review_desktop_navigation", {"s_m": 25500, "action": "zoom"})
            assert isinstance(navigation["navigation"], dict)
            assert navigation["navigation"]["version"] == 1
            assert navigation["navigation"]["action"] == "zoom"
            assert navigation["navigation"]["canonical_s_m"] == 25500
            assert navigation["navigation"]["option"] == {
                "alignment": "demo/road/B",
                "alignment_s_m": 25500,
                "east_m": 25500,
                "north_m": 0,
                "design_m": 102,
                "ground_m": 96,
                "terrain_source": "demo/survey/1",
            }

            invalid_arguments: list[tuple[str, dict[str, object]]] = [
                ("review_profile", {"limit": 101}),
                ("review_profile", {"limit": True}),
                ("review_profile", {"offset": 32}),
                ("review_section", {"s_m": 25501}),
                ("review_section", {"s_m": 25500, "limit": 101}),
                ("review_section", {"s_m": 25500, "offset": 12}),
                ("review_provenance", {"s_m": "25500"}),
                ("review_critical", {"limit": 21}),
                ("review_desktop_navigation", {"s_m": 25501}),
                ("review_desktop_navigation", {"s_m": True}),
                ("review_desktop_navigation", {"s_m": 25500, "action": "execute"}),
            ]
            for name, arguments in invalid_arguments:
                assert (await client.call_tool(name, arguments)).is_error

    asyncio.run(verify())


def test_review_mcp_stdio_caller_review() -> None:
    """Retain explicit NoData and source provenance when serving a caller's review."""
    pytest.importorskip("mcp.server.mcpserver", exc_type=ImportError)
    from mcp.client import Client
    from mcp.client.stdio import StdioServerParameters

    async def verify() -> None:
        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-c",
                "from dataclasses import replace\n"
                "from alignment_checker.review_demo import demo\n"
                "from alignment_checker.review_mcp import serve_review\n"
                "serve_review(replace(demo(gap=True), name='Caller review'))",
            ],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        async with Client(server, read_timeout_seconds=10, mode="legacy") as client:
            assert (await _query(client, "review_discovery"))["name"] == "Caller review"
            comparison = await _query(client, "review_comparison")
            assert comparison["option_unknown"] == 1
            assert comparison["paired_known"] == 30
            provenance = await _query(client, "review_provenance", {"s_m": 25500})
            assert provenance["option"] == {
                "alignment": "demo/road/B",
                "terrain_source": "demo/survey/gap",
                "terrain_resolution_m": 10,
                "ground_known": False,
                "reason": "nodata_support",
            }
            profile = await _query(client, "review_profile", {"offset": 15, "limit": 1})
            assert profile["rows"] == [
                {
                    "s_m": 25500,
                    "option_s_m": 25500,
                    "baseline_design_m": 105,
                    "option_design_m": 102,
                    "baseline_ground_m": 94,
                    "option_ground_m": None,
                    "baseline_depth_m": 11,
                    "option_depth_m": None,
                    "delta_m": None,
                    "baseline_reason": None,
                    "option_reason": "nodata_support",
                }
            ]
            section = await _query(client, "review_section", {"s_m": 25500, "offset": 5, "limit": 1})
            assert section["option"] == {
                "s_m": 25500,
                "east_m": 25500,
                "north_m": 0,
                "design_m": 102,
                "offsets": [[0, None]],
                "total_offsets": 11,
            }

    asyncio.run(verify())
