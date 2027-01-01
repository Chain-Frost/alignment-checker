"""Combine plan and profile observations in a pinned project snapshot."""

from dataclasses import dataclass

from alignment_checker.contracts import EngineeringLocation
from alignment_checker.geometry import AlignmentSample, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.project import ProjectSnapshot
from alignment_checker.vertical import VerticalProfile


@dataclass(frozen=True, slots=True)
class AlignmentGeometry:
    """Bind independent element partitions to the same ground-distance domain.

    Parameters
    ----------
    project : ProjectSnapshot
        Resolves the alignment revision, coordinate frame and vertical datum.
    plan : HorizontalAlignment
        Horizontal elements defining the engineering distance axis.
    profile : VerticalProfile
        Levels over exactly that axis, including declared reference mappings.
    """

    project: ProjectSnapshot
    plan: HorizontalAlignment
    profile: VerticalProfile

    def __post_init__(self) -> None:
        """Reject inconsistencies before sampling even the overlapping portion."""
        if (
            type(self.project) is not ProjectSnapshot
            or type(self.plan) is not HorizontalAlignment
            or type(self.profile) is not VerticalProfile
        ):
            raise TypeError("Expected a project, plan and profile")
        profile = self.profile
        domain, frame = self.project.resolve(EngineeringLocation(profile.alignment, profile.spatial_context, 0))
        if self.plan.domain != domain or profile.plan_length_m != domain.length_m:
            raise ValueError("Plan and profile must match the complete project domain")
        if profile.vertical_datum != frame.vertical_datum:
            raise ValueError("Profile datum differs from the assigned frame")

    def sample(self, query: SampleQuery) -> AlignmentSample:
        """Evaluate one canonical query with the same approach in both kernels."""
        return self.project.sample(self._evaluate, query)

    def _evaluate(self, query: SampleQuery) -> AlignmentSample:
        z = self.profile.sample(query)
        xy = self.plan.evaluate(query.location, approach=query.approach)
        return AlignmentSample(
            query,
            xy.element_id,
            z.profile_element_id,
            xy.east_m,
            xy.north_m,
            z.elevation_m,
            xy.heading_rad,
            xy.curvature_per_m,
            z.grade_dz_ds,
        )
