"""Closed component meshes shared by the preview and both text exporters."""

from math import cos, pi, sin, tau


def mesh(part, sides=24):
    """Return vertices in mm and outward-facing polygons with zero-based indices."""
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

    if shape in ("box", "gable"):
        cross = [(-1, -1), (1, -1)] + ([(0, 1)] if shape == "gable" else [(1, 1), (-1, 1)])
        front, back = (ring((x, y, z) for x, z in cross) for y in (-1, 1))
        faces.extend([front, back[::-1]])
        for i in range(len(front)):
            faces.append([front[i-1], back[i-1], back[i], front[i]])
        return points, faces

    def circle(r, z):
        if r == 0:
            return ring([(0, 0, z)])
        return ring((r * cos(tau * i / sides), r * sin(tau * i / sides), z) for i in range(sides))

    if shape == "ellipsoid":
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
