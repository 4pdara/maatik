from draw import *
import random
B = "#2f6fb5"  # the outline: the same blue, lighter, so that it is seen beside the ink
def wrap(x0, x1, y, h, n, w, color=N, fill="#dfe6f0", seed=0, amp=0):
    """The model's outline: it keeps close to the ink, rises over what rises and drops under what drops."""
    up = [(0, -.1), (.035, -.98), (.20, -.98), (.26, -.66), (.62, -.66), (.68, -.74), (.97, -.74), (1, -.5)]
    if seed % 3 == 1: up = [(0, -.1), (.03, -.7), (.48, -.7), (.54, -1), (.68, -1), (.74, -.7), (.97, -.7), (1, -.4)]
    if seed % 3 == 2: up = [(0, -.2), (.03, -.72), (.76, -.72), (.81, -1), (.94, -1), (1, -.5)]
    pts = up + [(1 - a, -b) for a, b in up]
    return f'<polygon points="{" ".join(f"{x0+(x1-x0)*a:.1f},{y+h*b:.1f}" for a, b in pts)}" fill="{fill}" stroke="{color}" stroke-width="{w}" stroke-linejoin="round"/>'
def rows(o, ys, active, full, h, inkh, w, rule, x=(330, 694), dots=True, n=9, dotr=19, dx=(304, 720)):
    for i, y in enumerate(ys):
        if i == active:
            o += [wrap(x[0], x[1], y, h, n, w), ink(x[0] + h * .42, x[1] - h * .42, y, inkh)]
        elif full:
            o += [wrap(x[0], x[1], y, h * .72, n, w * .62, fill="none", seed=i + 5), f'<rect x="{x[0]+34}" y="{y-rule/2}" width="{x[1]-x[0]-68}" height="{rule}" fill="{N}"/>']
        else:
            o += [f'<circle cx="{c}" cy="{y}" r="{dotr}" fill="{N}"/>' for c in dx] if dots else []
            o.append(f'<rect x="{x[0]+16}" y="{y-rule/2}" width="{x[1]-x[0]-32}" height="{rule}" fill="{N}"/>')
    return o
A = {"big": lambda: rows([page(252, 146, 520, 732)], (254, 426, 598, 770), 1, False, 66, 48, 11, 10, x=(296, 728)),
     "mid": lambda: rows([page(200, 112, 624, 800)], (244, 512, 780), 1, False, 116, 84, 24, 28, x=(268, 756), dotr=32, dx=(274, 750), n=6),
     "small": lambda: [page(128, 64, 768, 896), f'<rect x="256" y="192" width="512" height="64" fill="{N}"/>',
        f'<rect x="224" y="352" width="576" height="320" fill="#dfe6f0" stroke="{N}" stroke-width="64"/>', f'<rect x="320" y="448" width="384" height="128" fill="{K}"/>',
        f'<rect x="256" y="768" width="512" height="64" fill="{N}"/>']}
C = {"big": lambda: rows([page(232, 146, 560, 732)], (254, 426, 598, 770), 1, True, 66, 46, 11, 12, x=(284, 740)),
     "mid": lambda: rows([page(200, 112, 624, 800)], (252, 512, 772), 1, True, 112, 80, 24, 30, x=(262, 762), n=6), "small": A["small"]}
for k, d in (("A", A), ("C", C)):
    for n, f in d.items():
        b = f()
        if k == "A" and n == "big": b = [x.replace('x="312" ', 'x="346" ').replace('width="400"', 'width="332"') for x in b]
        if k == "A" and n == "mid":  # the ruled lines between their holes
            b = [x.replace('x="284" ', 'x="330" ').replace('width="456"', 'width="364"') for x in b]
        open(f"{k}-{n}.svg", "w").write(svg(b, 180 if n != "small" else 128))
