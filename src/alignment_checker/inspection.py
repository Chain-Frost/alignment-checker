"""Optional interactive PyVista inspection of revisioned meshes in metric coordinates."""

from importlib import import_module
from io import BytesIO

from .review_mesh import Mesh, MeshKind


def inspect_meshes(parts: tuple[Mesh, ...], *, clip: bool = True, off_screen: bool = False) -> bytes | None:
    """Orbit and pick surface vertices, optionally clipping all actors with one plane.

    Parameters
    ----------
    parts : tuple of Mesh
        Ground and formation triangles in one common frame. No vertical exaggeration.
    clip : bool
        Start with an east-facing plane through the scene centre. Drag the
        widget to translate or rotate the cut. Disable to see the entire scene.
    off_screen : bool
        Return a PNG instead of opening a window. Requires a working VTK render backend.
    """
    if not parts or not any(p.triangles for p in parts):
        raise ValueError("No supported triangles to inspect")
    if len({p.name for p in parts}) != len(parts) or any(p.frame != parts[0].frame for p in parts):
        raise ValueError("Expected distinct names and one common frame")
    try:
        pv = import_module("pyvista")
        vtk = import_module("vtkmodules.vtkCommonDataModel")
    except ImportError as exc:
        raise RuntimeError("Install alignment-checker[viewer] to inspect meshes") from exc
    scene = pv.Plotter(off_screen=off_screen, window_size=(1280, 800))
    try:
        plane = vtk.vtkPlane()
        for p in parts:
            if not p.triangles:
                continue
            faces = [n for face in p.triangles for n in (3, *face)]
            surface = pv.PolyData(list(p.vertices), faces, force_float=False)
            ground = p.kind == MeshKind.TERRAIN
            actor = scene.add_mesh(
                surface,
                color="#7baf92" if ground else "#df853e",
                opacity=0.8 if ground else 1.0,
                label=f"{p.name} · {p.source.entity_id}/{p.source.revision_id}",
            )
            if clip:
                actor.mapper.AddClippingPlane(plane)
        if clip:

            def move(normal: tuple[float, float, float], origin: tuple[float, float, float]) -> None:
                plane.SetNormal(normal)
                plane.SetOrigin(origin)

            scene.add_plane_widget(move, normal="x", origin=scene.center, interaction_event="always")
        scene.add_legend()
        scene.add_axes()
        scene.add_text(f"XYZ (m) · {parts[0].frame.vertical_datum}", position="lower_left", font_size=10)
        scene.view_isometric()
        if off_screen:
            output = BytesIO()
            scene.show(auto_close=False)
            scene.screenshot(output)
            return output.getvalue()

        def picked(point: tuple[float, float, float]) -> None:
            x, y, z = point
            scene.add_text(
                f"E {x:.3f}   N {y:.3f}   RL {z:.3f} m", name="selection", position="lower_right", font_size=11
            )

        scene.enable_point_picking(callback=picked)
        scene.show()
        return None
    finally:
        scene.close()
