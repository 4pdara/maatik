# Three drawings of one mark: the smaller the icon, the fewer and thicker its lines.
N, P, K = "#1e3557", "#f4efe6", "#221d16"
def page(x, y, w, h): return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{P}"/>'
def ink(x0, x1, y, t):  # the pen's stroke: slanted ends, a small spur at each, as in the chosen picture
    s, h = t * .78, t / 2
    return (f'<path fill="{K}" d="M{x0+s:.1f} {y-h:.1f} L{x1-t*.12:.1f} {y-h:.1f} Q{x1+t*.1:.1f} {y-h:.1f} {x1-t*.05:.1f} {y-h+t*.17:.1f} '
            f'L{x1-s:.1f} {y+h+t*.16:.1f} Q{x1-s-t*.13:.1f} {y+h+t*.2:.1f} {x1-s-t*.13:.1f} {y+h:.1f} '
            f'L{x0+t*.12:.1f} {y+h:.1f} Q{x0-t*.1:.1f} {y+h:.1f} {x0+t*.05:.1f} {y+h-t*.17:.1f} '
            f'L{x0+s:.1f} {y-h-t*.16:.1f} Q{x0+s+t*.13:.1f} {y-h-t*.2:.1f} {x0+s+t*.13:.1f} {y-h:.1f} Z"/>')
def big():
    o = [page(252, 146, 520, 732)]
    for i, y in enumerate((272, 432, 592, 752)):
        o += [f'<circle cx="{c}" cy="{y}" r="19" fill="{N}"/>' for c in (304, 720)]
        o.append(ink(338, 686, y, 46) if i == 1 else f'<rect x="346" y="{y-5}" width="332" height="10" fill="{N}"/>')
    return o
def mid():
    o = [page(216, 112, 592, 800)]
    for i, y in enumerate((272, 512, 752)):
        o += [f'<circle cx="{c}" cy="{y}" r="32" fill="{N}"/>' for c in (290, 734)]
        o.append(ink(346, 678, y, 88) if i == 1 else f'<rect x="352" y="{y-14}" width="320" height="28" fill="{N}"/>')
    return o
def small():  # on a grid of 16: every edge falls on a pixel at 16 and 32
    return [page(192, 64, 640, 896), f'<rect x="320" y="256" width="384" height="64" fill="{N}"/>',
            f'<path fill="{K}" d="M320 448H704V576H320Z"/>', f'<rect x="320" y="704" width="384" height="64" fill="{N}"/>']
def svg(body, rx=0, bg=True, scale=1.0):
    r = f'<rect width="1024" height="1024" rx="{rx}" fill="{N}"/>' if bg else ""
    t = f'<g transform="translate({512*(1-scale):.2f} {512*(1-scale):.2f}) scale({scale})">' if scale != 1 else "<g>"
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">{r}{t}{"".join(body)}</g></svg>\n'
if __name__ == "__main__":
    for n, f in (("big", big), ("mid", mid), ("small", small)): open(n + ".svg", "w").write(svg(f(), 180 if n != "small" else 128))
