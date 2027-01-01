"""Generate crisp multi-resolution Windows icon assets for Gemini Helium Dive."""

from pathlib import Path
from PIL import Image, ImageDraw


def build_icon(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)

    # Outer rounded badge (deep slate-navy gradient feel via layered shapes)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(14, 20, 38, 255),
        outline=(56, 189, 248, 230),
        width=max(2, size // 42),
    )

    # Inner ambient glow ring
    cx, cy = size // 2, size // 2
    r_outer = int(size * 0.31)
    r_inner = int(size * 0.19)
    draw.ellipse(
        [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
        outline=(99, 102, 241, 210),
        width=max(3, size // 28),
    )

    # 4-point Gemini-inspired sparkle / reticle star in bright cyan-to-white
    star_r = int(size * 0.25)
    star_in = int(size * 0.075)
    pts = [
        (cx, cy - star_r),
        (cx + star_in, cy - star_in),
        (cx + star_r, cy),
        (cx + star_in, cy + star_in),
        (cx, cy + star_r),
        (cx - star_in, cy + star_in),
        (cx - star_r, cy),
        (cx - star_in, cy - star_in),
    ]
    draw.polygon(pts, fill=(56, 189, 248, 255))

    # Bright core highlight
    draw.ellipse(
        [cx - r_inner // 3, cy - r_inner // 3, cx + r_inner // 3, cy + r_inner // 3],
        fill=(240, 249, 255, 255),
    )

    # Small pointer cursor triangle hinting desktop control
    p_base = int(size * 0.67)
    cursor_pts = [
        (p_base - int(size * 0.02), p_base - int(size * 0.05)),
        (p_base + int(size * 0.16), p_base + int(size * 0.04)),
        (p_base + int(size * 0.07), p_base + int(size * 0.07)),
        (p_base + int(size * 0.04), p_base + int(size * 0.16)),
    ]
    draw.polygon(cursor_pts, fill=(248, 250, 252, 255), outline=(14, 20, 38, 255))
    return img


def main() -> None:
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    master = build_icon(512)
    master.save(assets_dir / "gemini_helium_dive.png", format="PNG")
    master.save(
        assets_dir / "gemini_helium_dive.ico",
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"Generated icons in {assets_dir}")


if __name__ == "__main__":
    main()
