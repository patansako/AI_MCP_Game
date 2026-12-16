"""Closed component meshes shared by the preview and both text exporters."""

from dataclasses import dataclass
from math import cos, pi, radians, sin, tau

from objects3d import Part


@dataclass(frozen=True)
class Solid(Part):
    """Design-mode metadata stays out of the eight-field benchmark format."""
    color: tuple = ()
    yaw: float = 0
    profile: tuple = ()


def mesh(part, sides=24):
    """Return vertices in mm and outward-facing polygons with zero-based indices."""
    points, faces = _mesh(part, sides)
    if isinstance(part, Solid) and part.yaw:
        # Keep the specified outer dimensions so face anchors stay valid.
        a = radians(part.yaw)
        xy = [(cos(a)*(x-part.x)-sin(a)*(y-part.y), sin(a)*(x-part.x)+cos(a)*(y-part.y))
              for x, y, _ in points]
        xs, ys = zip(*xy)
        x0, y0 = min(xs), min(ys)
        sx, sy = part.w/(max(xs)-x0), part.d/(max(ys)-y0)
        points = [(part.x-part.w/2+(x-x0)*sx, part.y-part.d/2+(y-y0)*sy, z)
                  for (x, y), (_, _, z) in zip(xy, points)]
    return points, faces


def _mesh(part, sides):
    points, faces = [], []
    shape = part.shape

    def ring(coords):
        indices = []
        for x, y, z in coords:
            if shape == "cylinder_y":
                y, z = z, -y
            if shape == "cylinder_x":
                x, y, z = z, x, y
            indices.append(len(points))
            points.append((part.x + x * part.w / 2, part.y + y * part.d / 2,
                           part.z + (z + 1) * part.h / 2))
        return indices

    if shape == "ring":
        # A closed tube around Z. Split curved quads for the flat-face rasterizer.
        rings = [ring(((.74+.26*cos(t))*cos(a), (.74+.26*cos(t))*sin(a), sin(t))
                      for t in (tau*j/12 for j in range(12)))
                 for a in (tau*i/sides for i in range(sides))]
        for i, row in enumerate(rings):
            prev = rings[i-1]
            for j, vertex in enumerate(row):
                faces.extend([[prev[j-1], row[j-1], vertex], [prev[j-1], vertex, prev[j]]])
        return points, faces

    if shape in ("box", "gable", "slope_left", "slope_right", "wedge", "taper", "polygon"):
        cross = [(-1, -1), (1, -1)] + ([(0, 1)] if shape == "gable" else [(1, 1), (-1, 1)])
        if shape.startswith("slope_"):
            thickness = 2*130/part.h
            cross = [(-1, -1), (1, 1-thickness), (1, 1), (-1, -1+thickness)]
            if shape == "slope_right":
                cross = [(-x, z) for x, z in reversed(cross)]
        if shape == "wedge":
            cross = [(-1, -1), (1, -1), (1, 1)]
        elif shape == "taper":
            cross = [(-1, -1), (1, -1), (.62, 1), (-.62, 1)]
        elif shape == "polygon":
            cross = part.profile
        front, back = (ring((x, y*(.88-.12*z if shape == "taper" else 1), z)
                            for x, z in cross) for y in (-1, 1))
        if len(cross) <= 4:
            faces.extend([front, back[::-1]])
        else:
            for cap in (front, back[::-1]):
                faces.extend([[cap[0], cap[i-1], cap[i]] for i in range(2, len(cap))])
        for i in range(len(front)):
            faces.append([front[i-1], back[i-1], back[i], front[i]])
        return points, faces

    def circle(r, z):
        if r == 0:
            return ring([(0, 0, z)])
        ry = r/sin(pi/3) if shape == "hexagon" else r
        return ring((r * cos(tau * i / sides), ry * sin(tau * i / sides), z) for i in range(sides))

    if shape == "hexagon":
        sides = 6
    if shape in ("ellipsoid", "sphere"):
        angles = [pi * i / (sides // 2) for i in range(1, sides // 2)]
        rings = [circle(0, -1), *(circle(sin(a), -cos(a)) for a in angles), circle(0, 1)]
    else:
        rings = [circle(1, -1), circle(0 if shape == "cone" else 1, 1)]
        # Fan caps keep DXF faces within the four-vertex limit.
        for i in range(1, sides - 1):
            faces.append([rings[0][0], rings[0][i+1], rings[0][i]])
            if shape != "cone":
                faces.append([rings[1][0], rings[1][i], rings[1][i+1]])
    for bottom, top in zip(rings, rings[1:]):
        for i in range(sides):
            low = bottom if len(bottom) == 1 else [bottom[i-1], bottom[i]]
            high = top if len(top) == 1 else [top[i], top[i-1]]
            faces.append(low + high)
    return points, faces


def export_text(parts, fmt):
    if fmt not in ("obj", "dxf"):
        raise ValueError("Choose OBJ or DXF.")
    obj = fmt == "obj"
    lines = (["# 3D Object Lab | millimeters | Z up"] if obj else
             ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
              "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"])
    offset = 1
    for index, part in enumerate(parts, 1):
        points, faces = mesh(part)
        name = f"p{index:02}_{part.name.replace(' ', '_')[:24]}"
        if obj:
            lines.append("o " + name)
            lines.extend("v " + " ".join(f"{v:.9f}" for v in point) for point in points)
            lines.extend("f " + " ".join(str(offset + i) for i in face) for face in faces)
            offset += len(points)
        else:
            for face in faces:
                lines.extend(["0", "3DFACE", "8", name])
                for j, vertex in enumerate(face if len(face) == 4 else face + [face[-1]]):
                    for axis, value in enumerate(points[vertex], 1):
                        lines.extend([str(10 * axis + j), f"{value:.9f}"])
    if not obj:
        lines.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(lines) + "\n"
