from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


output = Path(sys.argv[1])
output.mkdir(exist_ok=True, parents=True)
font = ImageFont.truetype(Path(__file__).with_name("fonts") / "IBMPlexMono-SemiBold.ttf", 96)
digit_positions = (48, 111, 199, 262)
digit_top = 56
eye_origin = (342, 73)
eye_size = (80, 46)
expressions = {
    "Happy": ((74, 234, 132), (43, 159, 96)),
    "Focus": ((255, 201, 66), (193, 139, 33)),
    "Frown": ((255, 83, 96), (201, 52, 63)),
}
preview_sheet = Image.new("RGB", (490, 192 * len(expressions)))


def save(name, picture):
    portrait = picture.transpose(Image.Transpose.ROTATE_270)
    (output / f"{name}.rgba").write_bytes(portrait.tobytes())


def eyes(pose, panel, iris):
    image = Image.new("RGBA", eye_size, panel)
    draw = ImageDraw.Draw(image)
    for center in (23, 57):
        if pose == "Happy":
            draw.arc((center - 9, 15, center + 9, 35), 180, 360, fill=iris, width=4)
        else:
            width, height, middle = (16, 9, 24) if pose == "Focus" else (13, 13, 28)
            draw.rounded_rectangle(
                (center - width // 2, middle - height // 2, center + width // 2, middle + height // 2),
                radius=min(5, height // 2), fill=iris,
            )
            if pose == "Frown":
                slant = 4 if center == 23 else -4
                draw.line((center - 8, 13, center + 8, 13 + slant), fill=iris, width=3)
    return image


for mode, clock, iris, edge, panel in (
    ("awake", (242, 247, 252), (184, 240, 237), (48, 69, 80), (8, 24, 32)),
    ("aod", (143, 157, 170), (146, 201, 201), (30, 48, 59), (8, 16, 24)),
):
    base = Image.new("RGBA", (490, 192), (0, 0, 0, 255))
    draw = ImageDraw.Draw(base)
    for y in (86, 109):
        draw.ellipse((176, y - 3, 184, y + 3), fill=clock)
    draw.rounded_rectangle((334, 62, 430, 132), radius=19, fill=panel, outline=edge, width=2)

    digits = []
    for digit in range(10):
        mask = Image.new("L", (63, 82))
        ImageDraw.Draw(mask).text((2, 75), str(digit), font=font, fill=255, anchor="ls")
        mask = mask.point(lambda value: 255 if value >= 110 else 0)
        left, top, right, bottom = mask.getbbox()
        assert left > 0 and top > 0 and right < 63 and bottom < 82
        sprite = Image.new("RGBA", (63, 82), clock)
        sprite.putalpha(mask)
        save(f"{mode}-{digit}", sprite)
        digits.append(sprite)

    for row, (pose, (awake_dot, aod_dot)) in enumerate(expressions.items()):
        face = base.copy()
        ImageDraw.Draw(face).ellipse((446, 73, 458, 85), fill=awake_dot if mode == "awake" else aod_dot)
        face.alpha_composite(eyes(pose, panel, iris), eye_origin)
        save(f"{mode}-{pose}-base", face)
        if mode == "awake":
            if pose == "Happy":
                save("eyes-open", eyes(pose, panel, iris))
                closed = Image.new("RGBA", eye_size, panel)
                draw_eyes = ImageDraw.Draw(closed)
                for center in (23, 57):
                    draw_eyes.rounded_rectangle((center - 8, 24, center + 8, 27), radius=2, fill=iris)
                save("eyes-closed", closed)
            preview = face.copy()
            for x, sample in zip(digit_positions, (0, 9, 4, 1)):
                preview.alpha_composite(digits[sample], (x, digit_top))
            preview_sheet.paste(preview.convert("RGB"), (0, row * 192))
            thumbnail = preview.transpose(Image.Transpose.ROTATE_270).resize((122, 310), Image.Resampling.LANCZOS)
            (output / f"preview-{pose}.rgba").write_bytes(thumbnail.tobytes())

preview_sheet.save(output / "preview.png")
