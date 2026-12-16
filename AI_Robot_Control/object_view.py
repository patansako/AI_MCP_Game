"""Orthographic, depth-tested preview for Tk without a graphics dependency."""

from math import ceil, cos, radians, sin, sqrt
import tkinter as tk

from object_mesh import mesh
from objects3d import role

COLORS = {
    "crown": (83, 209, 145), "trunk": (213, 148, 93), "branch": (196, 130, 74),
    "roof": (244, 127, 95), "window": (108, 204, 250), "door": (199, 136, 81),
    "wheel": (85, 99, 125), "cabin": (73, 139, 181), "body": (243, 214, 163),
    "other": (156, 174, 230),
}
HOUSE_COLORS = {
    "front_wall": (249, 224, 180), "side_wall": (249, 224, 180), "back_wall": (249, 224, 180),
    "gable_wall": (242, 210, 155), "roof_left": (182, 72, 47), "roof_right": (195, 80, 50),
    "ridge": (136, 54, 41), "chimney": (177, 100, 72), "cap": (88, 84, 84),
    "plinth": (128, 127, 120), "step": (186, 179, 162), "sill": (255, 246, 217),
    "frame": (62, 66, 72), "trim": (255, 248, 225), "panel": (151, 74, 41),
    "handle": (255, 202, 95),
    "siding": (205, 175, 134), "seam": (149, 57, 41),
    "vent_trim": (255, 248, 225), "vent": (53, 59, 70), "louver": (190, 162, 124),
}


def raster(width, height, scene, yaw, tilt):
    """Project, light and fill visible faces. Larger camera depth is nearer."""
    c, s = cos(radians(yaw)), sin(radians(yaw))
    u, v = cos(radians(tilt)), sin(radians(tilt))

    def project(x, y, z):
        forward = s*x - c*y
        return c*x + s*y, v*forward - u*z, u*forward + v*z

    projected = [([project(*point) for point in points], faces, color) for points, faces, color in scene]
    xs, ys, _ = zip(*(p for points, _, _ in projected for p in points))
    scale = .82 * min(width/(max(xs)-min(xs)), height/(max(ys)-min(ys)))
    dx, dy = (width-(min(xs)+max(xs))*scale)/2, (height-(min(ys)+max(ys))*scale)/2
    grid = (b"\x24\x34\x49" + b"\x17\x23\x34"*31) * (width//32+1)
    pixels = bytearray((b"\x24\x34\x49"*width + grid[:width*3]*31)*(height//32+1))
    depth = [-float("inf")] * (width*height)
    for points, faces, color in projected:
        vertices = [(x*scale+dx, y*scale+dy, z*scale) for x, y, z in points]
        for face in faces:
            polygon = [vertices[i] for i in face]
            (x, y, z), (a, b, d), (e, f, g) = polygon[:3]
            nx = (b-y)*(g-z) - (d-z)*(f-y)
            ny = (d-z)*(e-x) - (a-x)*(g-z)
            nz = (a-x)*(f-y) - (b-y)*(e-x)
            if nz >= -1e-10:
                continue
            light = .58 + .42 * max(0, (.36*nx+.8*ny-.46*nz)/sqrt(nx*nx+ny*ny+nz*nz))
            rgb = bytes(int(k*light) for k in color)
            # Scan each convex face between its left and right edges.
            rows = {}
            for i, (x1, y1, _) in enumerate(polygon):
                x2, y2, _ = polygon[i-1]
                for row in range(ceil(min(y1, y2)), ceil(max(y1, y2))):
                    col = ceil(x1+(row-y1)*(x2-x1)/(y2-y1))
                    if row not in rows:
                        rows[row] = col
                        continue
                    start, end = sorted((col, rows[row]))
                    value = z - (nx*(start-x)+ny*(row-y))/nz
                    step = -nx/nz
                    for idx in range(row*width+start, row*width+end):
                        if value >= depth[idx]:
                            depth[idx] = value
                            pixels[idx*3:idx*3+3] = rgb
                        value += step
    return f"P6\n{width} {height}\n255\n".encode() + pixels[:width*height*3]


class Preview(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, bg="#172334", highlightthickness=0, width=420, height=260)
        self.scene = []
        self.yaw, self.tilt = 32, 22
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", self.start_drag)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<Double-Button-1>", lambda _: self.angle(32, 22))

    def start_drag(self, event):
        self.anchor = (event.x, event.y, self.yaw, self.tilt)

    def drag(self, event):
        x, y, yaw, tilt = self.anchor
        self.angle(yaw+(event.x-x)*.6, max(-90, min(90, tilt+(event.y-y)*.5)))

    def angle(self, yaw, tilt):
        self.yaw, self.tilt = yaw, tilt
        self.draw()

    def show(self, parts):
        self.scene = [(*mesh(p), getattr(p, "color", ()) or HOUSE_COLORS.get(p.name, COLORS[role(p)]))
                      for p in parts]
        self.draw()

    def draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        self.delete("all")
        if not self.scene:
            self.create_text(w/2, h/2, text="3D preview\nYour model will appear here after a valid reply.",
                             justify="center", fill="#99abc3", font=("Segoe UI", 11))
            return
        if w < 10 or h < 10:
            return
        image = raster(w, h, self.scene, self.yaw, self.tilt)
        self.photo = tk.PhotoImage(master=self, data=image, format="PPM")
        self.create_image(0, 0, image=self.photo, anchor="nw")
