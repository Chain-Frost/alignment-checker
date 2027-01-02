"""Serve a supplied alignment screening review through read-only MCP tools."""

import json
from argparse import ArgumentParser
from typing import Annotated, Literal, TypedDict, cast

from .review import Point, Review, Row
from .review_demo import demo

_MAX_PROFILE_ROWS = 100
_MAX_SECTION_OFFSETS = 100
_MAX_CRITICAL_ROWS = 20
_MAX_NAVIGATION_BYTES = 32_768


class _Evidence(TypedDict):
    evidence: Literal["screening_samples"]


class _Frame(TypedDict):
    project_id: str
    entity_id: str
    revision_id: str
    horizontal_crs: str
    vertical_datum: str
    horizontal_unit: str
    vertical_unit: str
    distance_basis: str
    coordinate_epoch: float | None


class _Discovery(_Evidence):
    name: str
    physical_level: str
    frame: _Frame
    start_m: float
    end_m: float
    context_m: float
    sample_count: int
    selected_sample_count: int
    editable_interval_count: int


class _Comparison(_Evidence):
    samples: int
    baseline_unknown: int
    option_unknown: int
    paired_known: int
    min_delta_m: float | None
    max_delta_m: float | None


class _ProfileRow(TypedDict):
    s_m: float
    option_s_m: float
    baseline_design_m: float
    option_design_m: float
    baseline_ground_m: float | None
    option_ground_m: float | None
    baseline_depth_m: float | None
    option_depth_m: float | None
    delta_m: float | None
    baseline_reason: str | None
    option_reason: str | None


class _Profile(_Evidence):
    rows: list[_ProfileRow]
    next_offset: int | None
    total_rows: int


class _SectionPoint(TypedDict):
    s_m: float
    east_m: float
    north_m: float
    design_m: float
    offsets: tuple[tuple[float, float | None], ...]
    total_offsets: int


class _Section(_Evidence):
    s_m: float
    baseline: _SectionPoint
    option: _SectionPoint
    next_offset: int | None


class _Critical(_Evidence):
    rows: list[_ProfileRow]


class _Source(TypedDict):
    alignment: str
    terrain_source: str
    terrain_resolution_m: float
    ground_known: bool
    reason: str | None


class _Provenance(_Evidence):
    s_m: float
    physical_level: str
    frame: _Frame
    baseline: _Source
    option: _Source


class _NavigationReview(TypedDict):
    name: str
    project_id: str
    frame_id: str
    frame_revision: str
    design_level: str
    window_start_m: float
    window_end_m: float
    context_m: float


class _NavigationPoint(TypedDict):
    alignment: str
    alignment_s_m: float
    east_m: float
    north_m: float
    design_m: float
    ground_m: float | None
    terrain_source: str


class _NavigationRequest(TypedDict):
    version: Literal[1]
    action: Literal["select", "zoom"]
    canonical_s_m: float
    review: _NavigationReview
    baseline: _NavigationPoint
    option: _NavigationPoint


class _Navigation(_Evidence):
    navigation: _NavigationRequest


def _navigation_point(point: Point) -> _NavigationPoint:
    return {
        "alignment": point.alignment,
        "alignment_s_m": point.s_m,
        "east_m": point.east_m,
        "north_m": point.north_m,
        "design_m": point.design_m,
        "ground_m": point.ground_m,
        "terrain_source": point.source,
    }


def _profile_row(row: Row) -> _ProfileRow:
    return {
        "s_m": row.s_m,
        "option_s_m": row.option.s_m,
        "baseline_design_m": row.baseline.design_m,
        "option_design_m": row.option.design_m,
        "baseline_ground_m": row.baseline.ground_m,
        "option_ground_m": row.option.ground_m,
        "baseline_depth_m": row.baseline.depth_m,
        "option_depth_m": row.option.depth_m,
        "delta_m": row.delta_m,
        "baseline_reason": row.baseline.reason,
        "option_reason": row.option.reason,
    }


def _section_point(point: Point, offset: int, limit: int) -> _SectionPoint:
    return {
        "s_m": point.s_m,
        "east_m": point.east_m,
        "north_m": point.north_m,
        "design_m": point.design_m,
        "offsets": point.offsets[offset : offset + limit],
        "total_offsets": len(point.offsets),
    }


def _source(point: Point) -> _Source:
    return {
        "alignment": point.alignment,
        "terrain_source": point.source,
        "terrain_resolution_m": point.resolution_m,
        "ground_known": point.ground_m is not None,
        "reason": point.reason,
    }


def _comparison(selected: tuple[Row, ...]) -> _Comparison:
    deltas = [delta for row in selected if (delta := row.delta_m) is not None]
    return {
        "evidence": "screening_samples",
        "samples": len(selected),
        "baseline_unknown": sum(row.baseline.ground_m is None for row in selected),
        "option_unknown": sum(row.option.ground_m is None for row in selected),
        "paired_known": len(deltas),
        "min_delta_m": min(deltas, default=None),
        "max_delta_m": max(deltas, default=None),
    }


def serve_review(review: Review) -> None:
    """Serve an authorised in-memory review over stdio until the client exits.

    Parameters
    ----------
    review : Review
        Immutable screening evidence provided by the launcher. The query tools
        expose data from this review to the connected client.
    """
    try:
        from mcp.server import MCPServer
        from mcp.server.mcpserver.exceptions import ToolError
        from mcp.types import ToolAnnotations
        from pydantic import Field
    except ImportError as exc:
        raise RuntimeError("Install alignment-checker[mcp] to serve an MCP review.") from exc

    server = MCPServer[None](
        "alignment-checker-review",
        instructions=(
            "Read-only access to one alignment screening review. Begin with review_discovery. "
            "All chainages are canonical horizontal ground metres. Missing ground evidence has null elevations and depths. "
            "Sampled screening evidence cannot establish continuous coverage or design compliance."
        ),
    )
    read_only = ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )
    selected = review.selected
    comparison = _comparison(selected)
    critical = review.critical(_MAX_CRITICAL_ROWS)
    frame: _Frame = {
        "project_id": review.frame.ref.project_id,
        "entity_id": review.frame.ref.entity_id,
        "revision_id": review.frame.ref.revision_id,
        "horizontal_crs": review.frame.horizontal_crs,
        "vertical_datum": review.frame.vertical_datum,
        "horizontal_unit": review.frame.horizontal_unit,
        "vertical_unit": review.frame.vertical_unit,
        "distance_basis": review.frame.distance_basis.value,
        "coordinate_epoch": review.frame.coordinate_epoch,
    }

    def exact_row(s_m: float) -> Row:
        try:
            return review.at(s_m)
        except ValueError as exc:
            raise ToolError("No sample at that exact baseline chainage. Use a chainage from review_profile.") from exc

    @server.tool(annotations=read_only)
    def review_discovery() -> _Discovery:
        """Identify the available review, frame, physical level and station window."""
        return {
            "evidence": "screening_samples",
            "name": review.name,
            "physical_level": review.level,
            "frame": frame,
            "start_m": review.window.start_m,
            "end_m": review.window.end_m,
            "context_m": review.window.context_m,
            "sample_count": len(review.rows),
            "selected_sample_count": len(selected),
            "editable_interval_count": len(review.window.editable),
        }

    @server.tool(annotations=read_only)
    def review_comparison() -> _Comparison:
        """Summarise signed option-minus-baseline depth changes within the selected window."""
        return comparison

    @server.tool(annotations=read_only)
    def review_profile(
        offset: Annotated[int, Field(strict=True, ge=0, description="Zero-based page offset")] = 0,
        limit: Annotated[int, Field(strict=True, ge=1, le=_MAX_PROFILE_ROWS)] = 50,
        include_context: Annotated[bool, Field(strict=True)] = False,
    ) -> _Profile:
        """Page through sampled profiles in baseline chainage order, optionally with context."""
        rows = review.rows if include_context else selected
        if offset > len(rows):
            raise ToolError("Profile offset exceeds the number of samples.")
        end = offset + limit
        return {
            "evidence": "screening_samples",
            "rows": [_profile_row(row) for row in rows[offset:end]],
            "next_offset": end if end < len(rows) else None,
            "total_rows": len(rows),
        }

    @server.tool(annotations=read_only)
    def review_section(
        s_m: Annotated[
            float, Field(strict=True, allow_inf_nan=False, ge=0, description="Sampled baseline chainage (m)")
        ],
        offset: Annotated[int, Field(strict=True, ge=0, description="Zero-based page offset")] = 0,
        limit: Annotated[int, Field(strict=True, ge=1, le=_MAX_SECTION_OFFSETS)] = 50,
    ) -> _Section:
        """Page native ground offsets (positive left) at one exact baseline sample."""
        row = exact_row(s_m)
        total = max(len(row.baseline.offsets), len(row.option.offsets))
        if offset > total:
            raise ToolError("Section offset exceeds the number of offsets.")
        end = offset + limit
        return {
            "evidence": "screening_samples",
            "s_m": row.s_m,
            "baseline": _section_point(row.baseline, offset, limit),
            "option": _section_point(row.option, offset, limit),
            "next_offset": end if end < total else None,
        }

    @server.tool(annotations=read_only)
    def review_critical(
        limit: Annotated[int, Field(strict=True, ge=1, le=_MAX_CRITICAL_ROWS)] = 5,
    ) -> _Critical:
        """List selected samples with the largest absolute known depth changes."""
        return {"evidence": "screening_samples", "rows": [_profile_row(row) for row in critical[:limit]]}

    @server.tool(annotations=read_only)
    def review_provenance(
        s_m: Annotated[
            float, Field(strict=True, allow_inf_nan=False, ge=0, description="Sampled baseline chainage (m)")
        ],
    ) -> _Provenance:
        """Trace alignment, terrain revision and terrain resolution at an exact sample."""
        row = exact_row(s_m)
        return {
            "evidence": "screening_samples",
            "s_m": row.s_m,
            "physical_level": review.level,
            "frame": frame,
            "baseline": _source(row.baseline),
            "option": _source(row.option),
        }

    @server.tool(annotations=read_only)
    def review_desktop_navigation(
        s_m: Annotated[
            float, Field(strict=True, allow_inf_nan=False, ge=0, description="Sampled baseline chainage (m)")
        ],
        action: Literal["select", "zoom"] = "select",
    ) -> _Navigation:
        """Return a local QGIS navigation request for the user to apply to the matching export."""
        row = exact_row(s_m)
        navigation: _NavigationRequest = {
            "version": 1,
            "action": action,
            "canonical_s_m": row.s_m,
            "review": {
                "name": review.name,
                "project_id": frame["project_id"],
                "frame_id": frame["entity_id"],
                "frame_revision": frame["revision_id"],
                "design_level": review.level,
                "window_start_m": review.window.start_m,
                "window_end_m": review.window.end_m,
                "context_m": review.window.context_m,
            },
            "baseline": _navigation_point(row.baseline),
            "option": _navigation_point(row.option),
        }
        if len(json.dumps(navigation, ensure_ascii=False, separators=(",", ":")).encode()) > _MAX_NAVIGATION_BYTES:
            raise ToolError("The navigation request exceeds the desktop transport size limit.")
        return {"evidence": "screening_samples", "navigation": navigation}

    server.run(transport="stdio")


def main() -> None:
    """Serve the synthetic demo over MCP stdio."""
    parser = ArgumentParser(description=main.__doc__)
    parser.add_argument("--fixed", action="store_true", help="Use the fixed-geometry synthetic review.")
    args = parser.parse_args()
    serve_review(demo(fixed=cast("bool", args.fixed)))


if __name__ == "__main__":
    main()
