"""Made-up strips and data.json for looking at the review page (no real manuscript)."""
import json, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
out = Path(sys.argv[1]); (out / "img").mkdir(parents=True, exist_ok=True)
font = ImageFont.truetype(sys.argv[2], 40)
words = "זה הדף הראשון של כתב היד לדוגמה בלבד".split()
random.seed(1); groups = []
for p in (1, 4):
    items = []
    for k in range(3):
        im = Image.new("L", (1300, 190), 215); d = ImageDraw.Draw(im)
        for r in (0, 65, 130):
            d.text((130, r + 5), " ".join(words)[::-1] + " " + " ".join(words[:4])[::-1], font=font, fill=60)
        key = f"sample-{p}-l{k}"; im.save(out / "img" / f"{key}.jpg")
        side = "left" if k != 1 else "right"; a, b = (160, 128) if side == "left" else (1050, 1085)
        op = [[160, 62], [1050, 62], [1050, 122], [160, 122]]; np = [[b if side == "left" else 160, 62], [1050 if side == "left" else b, 62], [1050 if side == "left" else b, 122], [b if side == "left" else 160, 122]]
        w = 380; left = b - .28 * w if side == "left" else b + .28 * w - w
        items.append({"key": key, "row": 3 + k * 4, "approved": k == 2, "text": " ".join(words), "old": " ".join(words[:-1]) + " בלב", "new": " ".join(words) if k != 1 else " ".join(words[2:]),
                      "img": key + ".jpg", "w": 1300, "h": 190, "oldPoly": op, "newPoly": np, "ends": [{"side": side, "from": a, "to": b, "gain": .8, "vb": [round(left), 0, w, 190]}],
                      "flags": ["נעלמו 2 מילים"] if k == 1 else [], "verdict": "הטקסט שלך נשאר כמו שהוא. הקריאה אחרי קרובה אליו יותר: 0 אותיות שגויות במקום 1." if k == 2 else "", "pick": "old" if k == 1 else "new"})
    groups.append({"name": "כתב יד לדוגמה", "page": p, "note": "", "items": items})
(out / "data.json").write_text(json.dumps(groups, ensure_ascii=False))
