"""Sample a pinned affine raster across tiles with explicit frame and support evidence."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum, auto
from fractions import Fraction
from math import ceil, cos, floor, fsum, hypot, isfinite, sin, ulp
from types import MappingProxyType

import numpy as np
from numpy.typing import NDArray
from shapely import Polygon, transform

from ._validation import finite_number, validate_identifier
from .contracts import RevisionRef
from .project import SpatialContext
from .spatial import FramedPolygon, validate_area_geometry, validate_metre_frame

type XY = tuple[float, float]
type XYZ = tuple[float, float, float]
type Cell = tuple[int, int]

_BUCKET_SIZE = 128


def _finite_tuple(values: tuple[float, ...], size: int, name: str) -> None:
    if type(values) is not tuple or len(values) != size:
        raise TypeError(f"{name} requires a tuple of {size} ordinates")
    for value in values:
        finite_number(value, name)


def _positive(value: float, name: str) -> None:
    if finite_number(value, name) <= 0:
        raise ValueError(f"{name} must be positive")


def _index_int(value: int, name: str, minimum: int = 0) -> None:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")


@dataclass(frozen=True, slots=True)
class OperationControl:
    """Independent known source/target east, north, up coordinates in metres."""

    source_xyz_m: XYZ
    target_xyz_m: XYZ

    def __post_init__(self) -> None:
        """Require three finite ordinates per frame."""
        _finite_tuple(self.source_xyz_m, 3, "Control source")
        _finite_tuple(self.target_xyz_m, 3, "Control target")


@dataclass(frozen=True, slots=True)
class SimilarityOperation:
    """Explicit planar rotation and scale with a constant vertical offset.

    The forward operation is target XY = translation + scale * R * source XY
    and target Z = source Z + vertical shift. Rotation is counterclockwise
    from east in radians and scale is target metres per source metre.
    Bounds describe the inclusive source XY domain (min east, min north,
    max east, max north). The operator compares both forward and inverse
    against independently supplied absolute controls. Supply the approved
    per-ordinate tolerance in metres. Provenance identifies the operation
    definition and independent control set.
    """

    ref: RevisionRef
    source: SpatialContext
    target: SpatialContext
    offset_m: XY
    scale: float
    rotation_rad: float
    vertical_shift_m: float
    source_bounds_m: tuple[float, float, float, float]
    controls: tuple[OperationControl, ...]
    control_source: str
    control_tolerance_m: float
    _cos: float = field(init=False, repr=False, compare=False)
    _sin: float = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate supported frames, operation coefficients and absolute controls."""
        validate_metre_frame(self.source)
        validate_metre_frame(self.target)
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected an operation revision")
        if self.ref.project_id != self.source.ref.project_id or self.ref.project_id != self.target.ref.project_id:
            raise ValueError("Operation and frames must belong to the same project")
        if self.source.ref == self.target.ref:
            raise ValueError("Operation must reference distinct frames")
        if self.source.coordinate_epoch != self.target.coordinate_epoch:
            raise ValueError("Operation requires compatible coordinate epochs")
        _finite_tuple(self.offset_m, 2, "Operation offset")
        _finite_tuple(self.source_bounds_m, 4, "Operation bounds")
        min_e, min_n, max_e, max_n = self.source_bounds_m
        if min_e >= max_e or min_n >= max_n:
            raise ValueError("Operation bounds must have positive extent")
        _positive(self.scale, "Operation scale")
        finite_number(self.vertical_shift_m, "Operation vertical shift")
        rotation = finite_number(self.rotation_rad, "Operation rotation")
        object.__setattr__(self, "_cos", cos(rotation))
        object.__setattr__(self, "_sin", sin(rotation))
        validate_identifier(self.control_source)
        if finite_number(self.control_tolerance_m, "Control tolerance") < 0:
            raise ValueError("Control tolerance must be nonnegative")
        if type(self.controls) is not tuple or not self.controls:
            raise ValueError("Operation requires independent absolute controls")
        for point in ((min_e, min_n), (min_e, max_n), (max_e, min_n), (max_e, max_n)):
            self.forward_xy(point)
        for control in self.controls:
            if type(control) is not OperationControl:
                raise TypeError("Expected an OperationControl")
            forward = self.forward(control.source_xyz_m)
            inverse = self._inverse(control.target_xyz_m)
            for measured, expected in (
                (forward, control.target_xyz_m),
                (inverse, control.source_xyz_m),
            ):
                if any(abs(a - b) > self.control_tolerance_m for a, b in zip(measured, expected, strict=True)):
                    raise ValueError("Operation fails an absolute control")

    def contains(self, source_xy_m: XY) -> bool:
        """Return whether a finite source point lies in the inclusive domain."""
        _finite_tuple(source_xy_m, 2, "Source XY")
        east, north = source_xy_m
        min_e, min_n, max_e, max_n = self.source_bounds_m
        return min_e <= east <= max_e and min_n <= north <= max_n

    def forward_xy(self, source_xy_m: XY) -> XY:
        """Transform an in-domain source XY point into the target frame."""
        if not self.contains(source_xy_m):
            raise ValueError("Point lies outside the operation domain")
        east, north = source_xy_m
        target = (
            self.offset_m[0] + self.scale * (self._cos * east - self._sin * north),
            self.offset_m[1] + self.scale * (self._sin * east + self._cos * north),
        )
        _finite_tuple(target, 2, "Transformed XY")
        return target

    def forward_xy_exact(self, source_xy_m: XY) -> tuple[Fraction, Fraction]:
        """Apply the stored coefficients without rounding intermediate XY."""
        if not self.contains(source_xy_m):
            raise ValueError("Point lies outside the operation domain")
        east, north = Fraction(source_xy_m[0]), Fraction(source_xy_m[1])
        cosine, sine = Fraction(self._cos), Fraction(self._sin)
        scale = Fraction(self.scale)
        return (
            Fraction(self.offset_m[0]) + scale * (cosine * east - sine * north),
            Fraction(self.offset_m[1]) + scale * (sine * east + cosine * north),
        )

    def forward(self, source_xyz_m: XYZ) -> XYZ:
        """Transform an in-domain source XYZ point into the target frame."""
        _finite_tuple(source_xyz_m, 3, "Source XYZ")
        east, north = self.forward_xy(source_xyz_m[:2])
        return east, north, finite_number(source_xyz_m[2] + self.vertical_shift_m, "Transformed Z")

    def _inverse(self, target_xyz_m: XYZ) -> XYZ:
        _finite_tuple(target_xyz_m, 3, "Target XYZ")
        x = (target_xyz_m[0] - self.offset_m[0]) / self.scale
        y = (target_xyz_m[1] - self.offset_m[1]) / self.scale
        source = (
            self._cos * x + self._sin * y,
            -self._sin * x + self._cos * y,
            target_xyz_m[2] - self.vertical_shift_m,
        )
        _finite_tuple(source, 3, "Transformed XYZ")
        return source

    def inverse(self, target_xyz_m: XYZ) -> XYZ:
        """Transform target XYZ after checking the computed source domain.

        A target coordinate produced by rounding a source boundary point can
        invert to just outside the source bounds. The domain is checked
        without expanding it or snapping the recovered point.
        """
        source = self._inverse(target_xyz_m)
        if not self.contains(source[:2]):
            raise ValueError("Point lies outside the operation domain")
        return source


@dataclass(frozen=True, slots=True)
class RasterGrid:
    """Global pixel-centre affine mapping and dimensions.

    Origin is the X/Y of the centre of row and column zero. Column and row
    steps are XY vectors in frame metres. The definition supports rotation,
    negative axis steps and skew. Bilinear coverage is bounded by outer
    sample centres, inclusive. Indexing runs row first.
    """

    rows: int
    columns: int
    origin_m: XY
    column_step_m: XY
    row_step_m: XY
    _inverse: tuple[float, float, float, float] = field(init=False, repr=False, compare=False)
    _exact_inverse: tuple[Fraction, Fraction, Fraction, Fraction] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Require a finite and invertible pixel-centre lattice."""
        _index_int(self.rows, "rows", 1)
        _index_int(self.columns, "columns", 1)
        _finite_tuple(self.origin_m, 2, "Grid origin")
        _finite_tuple(self.column_step_m, 2, "Column step")
        _finite_tuple(self.row_step_m, 2, "Row step")
        a, c = (Fraction(value) for value in self.column_step_m)
        b, d = (Fraction(value) for value in self.row_step_m)
        determinant = a * d - b * c
        if determinant == 0:
            raise ValueError("Grid transform is singular")
        exact_inverse = (d / determinant, -b / determinant, -c / determinant, a / determinant)
        try:
            inverse = (
                float(exact_inverse[0]),
                float(exact_inverse[1]),
                float(exact_inverse[2]),
                float(exact_inverse[3]),
            )
        except OverflowError as exc:
            raise ValueError("Grid inverse is unrepresentable") from exc
        if inverse == (0, 0, 0, 0):
            raise ValueError("Grid inverse is unrepresentable")
        finite_number(self.resolution_m, "Grid resolution")
        # Bound roundoff from the two affine terms and their sum with the
        # origin across the entire grid. A step needs a resolved component.
        magnitude = tuple(
            abs(origin) + abs(col) * (self.columns - 1) + abs(row) * (self.rows - 1)
            for origin, col, row in zip(self.origin_m, self.column_step_m, self.row_step_m, strict=True)
        )
        for bound in magnitude:
            finite_number(bound, "Grid coordinate magnitude")
        for count, step in ((self.columns, self.column_step_m), (self.rows, self.row_step_m)):
            if count > 1 and all(abs(delta) <= 4 * ulp(bound) for delta, bound in zip(step, magnitude, strict=True)):
                raise ValueError("Adjacent grid centres are not resolved across the frame extent")
        object.__setattr__(self, "_inverse", inverse)
        object.__setattr__(self, "_exact_inverse", exact_inverse)

    @property
    def resolution_m(self) -> float:
        """Return the larger of the two centre-to-centre axis spacings."""
        return max(hypot(*self.column_step_m), hypot(*self.row_step_m))

    def pixel_coordinates(self, xy_m: XY) -> tuple[float | Fraction, float | Fraction]:
        """Return fractional (column, row) and preserve the exact grid-line side.

        The inverse normally uses binary64. Near a lattice boundary, evaluate
        with exact fractions of the supplied binary64 numbers to preserve the
        stencil even if a fractional pixel rounds to an integer as a float.
        """
        _finite_tuple(xy_m, 2, "Raster XY")
        a, b, c, d = self._inverse
        x, y = xy_m[0] - self.origin_m[0], xy_m[1] - self.origin_m[1]
        column, row = a * x + b * y, c * x + d * y
        # Bound rounding in the coefficient conversion, origin subtraction,
        # products and sum using their uncancelled magnitudes. The bound is
        # for selecting exact arithmetic only. It does not move the point.
        dx = abs(xy_m[0]) + abs(self.origin_m[0])
        dy = abs(xy_m[1]) + abs(self.origin_m[1])
        if (
            isfinite(column)
            and isfinite(row)
            and abs(round(column) - column) > 8 * ulp(1.0) * (abs(a) * dx + abs(b) * dy)
            and abs(round(row) - row) > 8 * ulp(1.0) * (abs(c) * dx + abs(d) * dy)
        ):
            return column, row
        return self.exact_pixel_coordinates((Fraction(xy_m[0]), Fraction(xy_m[1])))

    def exact_pixel_coordinates(self, xy_m: tuple[Fraction, Fraction]) -> tuple[Fraction, Fraction]:
        """Map exact rational metre coordinates into the pixel lattice."""
        xa = xy_m[0] - Fraction(self.origin_m[0])
        ya = xy_m[1] - Fraction(self.origin_m[1])
        aa, bb, cc, dd = self._exact_inverse
        return aa * xa + bb * ya, cc * xa + dd * ya


@dataclass(frozen=True, slots=True, eq=False, init=False)
class RasterTile:
    """Versioned rectangular data and validity mask in the global grid.

    Start indices are zero-based. Values must be a float64 NumPy array
    and validity must be a same-shaped boolean array. Values where validity
    is false have no meaning. The tile copies arrays into immutable storage.
    Overlap is allowed so that adapters can supply duplicated seam halos.
    """

    ref: RevisionRef
    row: int
    column: int
    _values_m: NDArray[np.float64] = field(repr=False)
    _valid: NDArray[np.bool_] = field(repr=False)

    def __init__(
        self, ref: RevisionRef, row: int, column: int, values_m: NDArray[np.float64], valid: NDArray[np.bool_]
    ) -> None:
        """Freeze values and masks and reject nonfinite valid elevations."""
        if type(ref) is not RevisionRef:
            raise TypeError("Expected a tile revision")
        _index_int(row, "tile row")
        _index_int(column, "tile column")
        if values_m.dtype != np.dtype(np.float64) or valid.dtype != np.dtype(np.bool_):
            raise TypeError("Tile values require float64 and validity requires bool")
        if values_m.ndim != 2 or valid.shape != values_m.shape or not values_m.size:
            raise ValueError("Tile values and mask require the same nonempty two-dimensional shape")
        values = np.frombuffer(values_m.tobytes(), dtype=np.float64).reshape(values_m.shape)
        mask = np.frombuffer(valid.tobytes(), dtype=np.bool_).reshape(valid.shape)
        if not np.all(np.isfinite(values) | ~mask):
            raise ValueError("Valid elevations must be finite")
        object.__setattr__(self, "ref", ref)
        object.__setattr__(self, "row", row)
        object.__setattr__(self, "column", column)
        object.__setattr__(self, "_values_m", values)
        object.__setattr__(self, "_valid", mask)

    @property
    def shape(self) -> tuple[int, int]:
        """Return the number of rows and columns."""
        return self._values_m.shape[0], self._values_m.shape[1]

    def elevation(self, local_row: int, local_column: int) -> float | None:
        """Return the elevation or NoData for a tile-local cell index."""
        _index_int(local_row, "local row")
        _index_int(local_column, "local column")
        return float(self._values_m[local_row, local_column]) if self._valid[local_row, local_column] else None


@dataclass(frozen=True, slots=True)
class RasterSource:
    """Identify the raster revision, purpose, scenario, stage and source evidence.

    Scenario and stage use explicit IDs, including for baseline. Source and
    acquisition identify the origin and acquisition or model time. Optional
    accuracy contains the source-defined metric and confidence declaration.
    The engine carries these declarations without inferring survey accuracy.
    """

    ref: RevisionRef
    role: str
    scenario: str
    stage: str
    source: str
    acquisition: str
    accuracy: str | None = None

    def __post_init__(self) -> None:
        """Validate required evidence identifiers."""
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected a surface revision")
        for value in (self.role, self.scenario, self.stage, self.source, self.acquisition):
            validate_identifier(value)
        if self.accuracy is not None:
            validate_identifier(self.accuracy)


@dataclass(frozen=True, slots=True)
class RasterQuery:
    """Query XY in a pinned output frame at an explicit scenario and stage.

    The bilinear centre-lattice policy is fixed for this evaluator. An upper
    bound on centre spacing in output-frame metres is optional.
    """

    surface: RevisionRef
    frame: SpatialContext
    xy_m: XY
    scenario: str
    stage: str
    maximum_resolution_m: float | None = None

    def __post_init__(self) -> None:
        """Validate finite metre coordinates and project, stage and resolution."""
        validate_metre_frame(self.frame)
        if type(self.surface) is not RevisionRef:
            raise TypeError("Expected a surface revision")
        if self.surface.project_id != self.frame.ref.project_id:
            raise ValueError("Query and frame must belong to the same project")
        _finite_tuple(self.xy_m, 2, "Query XY")
        validate_identifier(self.scenario)
        validate_identifier(self.stage)
        if self.maximum_resolution_m is not None:
            _positive(self.maximum_resolution_m, "Maximum resolution")


class SurfaceStatus(StrEnum):
    """Availability of a value or requested coverage."""

    VALUE = auto()
    UNKNOWN = auto()
    UNSUPPORTED = auto()


class SurfaceReason(StrEnum):
    """Why an elevation or complete footprint support was unavailable."""

    OUTSIDE_COVERAGE = auto()
    NODATA_SUPPORT = auto()
    CONFLICTING_SEAM = auto()
    MISSING_STAGE = auto()
    INCOMPATIBLE_FRAME = auto()
    TRANSFORM_OUTSIDE_DOMAIN = auto()
    INSUFFICIENT_RESOLUTION = auto()
    NUMERICAL_RANGE = auto()


@dataclass(frozen=True, slots=True)
class SurfaceSample:
    """Sample evidence with elevation in the query frame only for VALUE.

    Support lists global (row, column) keys with mathematically positive
    tensor-product weights in the computed pixel coordinates. Resolution is
    the larger source axis spacing expressed in output-frame metres when the
    spatial binding is available. Source accuracy remains a source declaration.
    """

    query: RasterQuery
    source: RasterSource
    source_frame: SpatialContext
    status: SurfaceStatus
    reason: SurfaceReason | None = None
    elevation_m: float | None = None
    support: tuple[Cell, ...] = ()
    resolution_m: float | None = None
    operation: RevisionRef | None = None
    method: str = field(default="bilinear-centre-v1", init=False)


@dataclass(frozen=True, slots=True)
class FootprintSupport:
    """Full-area support check in the raster frame with all observed reasons."""

    footprint: RevisionRef
    source: RasterSource
    frame: SpatialContext
    covered: bool
    reasons: tuple[SurfaceReason, ...]
    resolution_m: float
    method: str = field(default="bilinear-centre-v1", init=False)


def _axis_support(index: float | Fraction) -> tuple[tuple[int, float], ...]:
    lower = floor(index)
    offset = index - lower
    if offset == 0:
        return ((lower, 1.0),)
    return (lower, float(1 - offset)), (lower + 1, float(offset))


def _rectangle(left: int, bottom: int, right: int, top: int) -> Polygon:
    return Polygon(((left, bottom), (right, bottom), (right, top), (left, top)))


@dataclass(frozen=True, slots=True, eq=False)
class RasterSurface:
    """Catalogue of immutable tiles on one affine grid and elevation frame.

    Resolve the declared coordinates, scenario, stage and dataset upstream.
    The index selects candidate tiles by global lattice keys. Every tile
    covering a required cell is compared before accepting that support.
    """

    source: RasterSource
    frame: SpatialContext
    grid: RasterGrid
    tiles: tuple[RasterTile, ...]
    _index: Mapping[Cell, tuple[RasterTile, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate metadata consistency and index the tile support."""
        validate_metre_frame(self.frame)
        if type(self.source) is not RasterSource or type(self.grid) is not RasterGrid or type(self.tiles) is not tuple:
            raise TypeError("Expected a raster source, grid and tuple of tiles")
        if self.source.ref.project_id != self.frame.ref.project_id:
            raise ValueError("Surface and frame must belong to the same project")
        index: dict[Cell, list[RasterTile]] = {}
        refs = {self.source.ref.entity_id}
        for tile in self.tiles:
            if type(tile) is not RasterTile:
                raise TypeError("Expected a RasterTile")
            if tile.ref.project_id != self.source.ref.project_id or tile.ref.entity_id in refs:
                raise ValueError("Tiles must have distinct entities in the surface project")
            refs.add(tile.ref.entity_id)
            end_row = tile.row + tile.shape[0]
            end_col = tile.column + tile.shape[1]
            if end_row > self.grid.rows or end_col > self.grid.columns:
                raise ValueError("Tile exceeds global raster bounds")
            for row in range(tile.row // _BUCKET_SIZE, (end_row - 1) // _BUCKET_SIZE + 1):
                for col in range(tile.column // _BUCKET_SIZE, (end_col - 1) // _BUCKET_SIZE + 1):
                    index.setdefault((row, col), []).append(tile)
        object.__setattr__(self, "_index", MappingProxyType({key: tuple(value) for key, value in index.items()}))

    def _cell(self, row: int, column: int) -> float | SurfaceReason:
        seen: set[float | None] = set()
        for tile in self._index.get((row // _BUCKET_SIZE, column // _BUCKET_SIZE), ()):
            r, c = row - tile.row, column - tile.column
            if 0 <= r < tile.shape[0] and 0 <= c < tile.shape[1]:
                seen.add(tile.elevation(r, c))
        if len(seen) > 1:
            return SurfaceReason.CONFLICTING_SEAM
        value = next(iter(seen), None)
        return SurfaceReason.NODATA_SUPPORT if value is None else value

    def sample(self, query: RasterQuery, operation: SimilarityOperation | None = None) -> SurfaceSample:
        """Evaluate the full nonzero bilinear stencil without extrapolating.

        An explicit operation maps query coordinates into the raster frame.
        The operation's vertical offset is inverted to return the elevation
        in the query frame. The operation supplies its own absolute controls.
        """
        if type(query) is not RasterQuery or (operation is not None and type(operation) is not SimilarityOperation):
            raise TypeError("Expected an explicit raster query and optional similarity operation")
        if query.surface != self.source.ref:
            raise ValueError("Query refers to a different surface revision")
        if query.frame.ref == self.frame.ref and query.frame != self.frame:
            raise ValueError("One frame revision has contradictory metadata")
        if operation is not None and (operation.source != query.frame or operation.target != self.frame):
            raise ValueError("Operation source and target must match query and raster frames")
        args = (query, self.source, self.frame)
        if (query.scenario, query.stage) != (self.source.scenario, self.source.stage):
            return SurfaceSample(*args, SurfaceStatus.UNKNOWN, SurfaceReason.MISSING_STAGE)
        if operation is None and query.frame != self.frame:
            return SurfaceSample(*args, SurfaceStatus.UNSUPPORTED, SurfaceReason.INCOMPATIBLE_FRAME)

        resolution = self.grid.resolution_m
        operation_ref = None
        if operation is not None:
            operation_ref = operation.ref
            resolution /= operation.scale
            if not operation.contains(query.xy_m):
                return SurfaceSample(
                    *args, SurfaceStatus.UNKNOWN, SurfaceReason.TRANSFORM_OUTSIDE_DOMAIN, operation=operation_ref
                )
        if not 0 < resolution < float("inf"):
            return SurfaceSample(
                *args, SurfaceStatus.UNSUPPORTED, SurfaceReason.NUMERICAL_RANGE, operation=operation_ref
            )

        def unavailable(reason: SurfaceReason, support: tuple[Cell, ...] = ()) -> SurfaceSample:
            return SurfaceSample(
                *args,
                SurfaceStatus.UNKNOWN,
                reason,
                support=support,
                resolution_m=resolution,
                operation=operation_ref,
            )

        if query.maximum_resolution_m is not None and resolution > query.maximum_resolution_m:
            return unavailable(SurfaceReason.INSUFFICIENT_RESOLUTION)
        column, row = (
            self.grid.pixel_coordinates(query.xy_m)
            if operation is None
            else self.grid.exact_pixel_coordinates(operation.forward_xy_exact(query.xy_m))
        )
        if not (0 <= column <= self.grid.columns - 1 and 0 <= row <= self.grid.rows - 1):
            return unavailable(SurfaceReason.OUTSIDE_COVERAGE)
        stencil = tuple((r, c, wy, wx) for r, wy in _axis_support(row) for c, wx in _axis_support(column))
        support = tuple((r, c) for r, c, _, _ in stencil)
        reasons: set[SurfaceReason] = set()
        terms: list[float] = []
        for r, c, wy, wx in stencil:
            value = self._cell(r, c)
            if isinstance(value, SurfaceReason):
                reasons.add(value)
            else:
                terms.append(value * (wy * wx))
        if SurfaceReason.CONFLICTING_SEAM in reasons:
            return unavailable(SurfaceReason.CONFLICTING_SEAM, support)
        if reasons:
            return unavailable(SurfaceReason.NODATA_SUPPORT, support)
        try:
            elevation = fsum(terms) - (0.0 if operation is None else operation.vertical_shift_m)
            elevation = finite_number(elevation, "Sample elevation")
        except OverflowError, ValueError:
            return unavailable(SurfaceReason.NUMERICAL_RANGE, support)
        return SurfaceSample(
            *args,
            SurfaceStatus.VALUE,
            elevation_m=elevation,
            support=support,
            resolution_m=resolution,
            operation=operation_ref,
        )

    def check_footprint(
        self,
        footprint: FramedPolygon,
        *,
        scenario: str,
        stage: str,
        maximum_resolution_m: float | None = None,
    ) -> FootprintSupport:
        """Check every positive-area portion of a footprint for raster support.

        The geometry must already use the raster frame. The footprint is
        transformed into global pixel coordinates for intersection with the
        bilinear patches. A positive-area patch needs all four centres even
        when its boundary contains individual supported samples.
        """
        if type(footprint) is not FramedPolygon:
            raise TypeError("Expected a pinned footprint")
        if footprint.frame != self.frame:
            raise ValueError("Footprint must use the pinned raster frame")
        validate_identifier(scenario)
        validate_identifier(stage)
        resolution = self.grid.resolution_m
        if maximum_resolution_m is not None:
            _positive(maximum_resolution_m, "Maximum resolution")
        if (scenario, stage) != (self.source.scenario, self.source.stage):
            return FootprintSupport(
                footprint.ref, self.source, self.frame, False, (SurfaceReason.MISSING_STAGE,), resolution
            )
        if maximum_resolution_m is not None and resolution > maximum_resolution_m:
            return FootprintSupport(
                footprint.ref, self.source, self.frame, False, (SurfaceReason.INSUFFICIENT_RESOLUTION,), resolution
            )

        def to_pixels(coordinates: NDArray[np.float64]) -> NDArray[np.float64]:
            converted = np.empty_like(coordinates)
            for index, point in enumerate(coordinates):
                column, row = self.grid.pixel_coordinates((float(point[0]), float(point[1])))
                for axis, ordinate in enumerate((column, row)):
                    rounded = float(ordinate)
                    if rounded.is_integer() and ordinate != rounded:
                        raise ArithmeticError("Footprint vertex rounds onto a raster grid line")
                    converted[index, axis] = rounded
            return converted

        try:
            pixel_area = transform(footprint.geometry, to_pixels)
            validate_area_geometry(pixel_area)
        except ArithmeticError, ValueError:
            return FootprintSupport(
                footprint.ref, self.source, self.frame, False, (SurfaceReason.NUMERICAL_RANGE,), resolution
            )
        min_c, min_r, max_c, max_r = pixel_area.bounds
        reasons: set[SurfaceReason] = set()
        if min_c < 0 or min_r < 0 or max_c > self.grid.columns - 1 or max_r > self.grid.rows - 1:
            reasons.add(SurfaceReason.OUTSIDE_COVERAGE)

        row_stop = min(self.grid.rows - 1, ceil(max_r)) if self.grid.columns > 1 else 0
        for row in range(max(0, floor(min_r)), row_stop):
            strip = _rectangle(0, row, self.grid.columns - 1, row + 1)
            strip_area = pixel_area.intersection(strip)  # pyright: ignore[reportUnknownMemberType]
            if strip_area.area == 0:
                continue
            start_col, _, end_col, _ = strip_area.bounds
            for col in range(max(0, floor(start_col)), min(self.grid.columns - 1, ceil(end_col))):
                patch = _rectangle(col, row, col + 1, row + 1)
                if not pixel_area.relate_pattern(patch, "T********"):
                    continue
                for r, c in ((row, col), (row + 1, col), (row, col + 1), (row + 1, col + 1)):
                    value = self._cell(r, c)
                    if isinstance(value, SurfaceReason):
                        reasons.add(value)
        return FootprintSupport(
            footprint.ref, self.source, self.frame, not reasons, tuple(sorted(reasons)), self.grid.resolution_m
        )
