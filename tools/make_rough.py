"""見本の領収書から、撮り方の悪い写真を作る。読み取りの測定用。文字は隠さないので、正解は元と同じ。"""
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

BOX = Path(__file__).resolve().parent.parent / "sample-data"
# 元の領収書, 縮める率, ぼけ, 明るさ
PICK = [("r02", .42, .8, .62), ("r05", .34, .7, .8), ("r08", .30, .6, .55), ("r09", .26, .7, .7),
        ("r12", .36, 1.0, .75), ("r13", .33, .8, .6), ("r15", .30, .8, .7), ("r16", .28, .6, .5)]


def main():
    out = BOX / "rough"
    out.mkdir(exist_ok=True)
    truth = json.loads((BOX / "truth.json").read_text(encoding="utf-8"))["2026-12"]
    answer = {}
    for n, (rid, scale, blur, light) in enumerate(PICK, 1):
        rnd = random.Random(n)
        im = Image.open(BOX / "inbox/2026-12" / f"{rid}.jpg").convert("RGB")
        im = im.rotate(rnd.uniform(-7, 7), expand=True, fillcolor=(118, 112, 104), resample=Image.BICUBIC)
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(blur))
        shade = Image.new("L", im.size, 255)
        d = ImageDraw.Draw(shade)
        for x in range(im.width):  # 手の影
            d.line((x, 0, x, im.height), fill=int(255 - 120 * x / im.width))
        im = Image.composite(im, ImageEnhance.Brightness(im).enhance(.45), shade)
        im = ImageEnhance.Brightness(im).enhance(light)
        noise = Image.effect_noise(im.size, 26).convert("RGB")
        im = Image.blend(im, noise, .10)
        im.save(out / f"x{n}.jpg", quality=42)
        answer[f"x{n}"] = {"from": rid, "reading": truth[rid]["reading"]}
    (BOX / "truth-rough.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
