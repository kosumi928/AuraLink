"""Generate crisp AuraLink PWA icons for iPhone Home Screen & manifest."""
from pathlib import Path
from PIL import Image, ImageDraw

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
WEB_DIR.mkdir(parents=True, exist_ok=True)


def make_icon(size: int) -> Image.Image:
    # Draw at 2x and downsample for smooth anti-aliasing
    s = size * 2
    img = Image.new("RGBA", (s, s), (9, 13, 22, 255))
    draw = ImageDraw.Draw(img)

    # Diagonal gradient background
    for y in range(s):
        t = y / float(s - 1)
        r = int(12 + 18 * t)
        g = int(20 + 48 * t)
        b = int(45 + 88 * t)
        draw.line([(0, y), (s, y)], fill=(r, g, b, 255))

    # Subtle glowing circle in center
    pad = int(s * 0.14)
    draw.ellipse([pad, pad, s - pad, s - pad], outline=(56, 189, 248, 220), width=max(4, s // 34))

    inner = int(s * 0.24)
    draw.ellipse([inner, inner, s - inner, s - inner], outline=(99, 102, 241, 180), width=max(3, s // 48))

    # Stylized link / bridge nodes (PC monitor left + iPhone right + pulse line)
    cx, cy = s // 2, s // 2
    w_pc = int(s * 0.24)
    h_pc = int(s * 0.17)
    pc_box = [cx - int(s * 0.28), cy - h_pc // 2 - int(s * 0.02), cx - int(s * 0.28) + w_pc, cy + h_pc // 2 - int(s * 0.02)]
    draw.rounded_rectangle(pc_box, radius=max(6, s // 36), fill=(56, 189, 248, 255))
    # PC stand
    stand_x = (pc_box[0] + pc_box[2]) // 2
    draw.rectangle([stand_x - s // 45, pc_box[3], stand_x + s // 45, pc_box[3] + s // 24], fill=(125, 211, 252, 255))
    draw.rounded_rectangle([stand_x - s // 14, pc_box[3] + s // 28, stand_x + s // 14, pc_box[3] + s // 18], radius=4, fill=(125, 211, 252, 255))

    # iPhone silhouette on right
    w_ph = int(s * 0.13)
    h_ph = int(s * 0.23)
    ph_box = [cx + int(s * 0.14), cy - h_ph // 2, cx + int(s * 0.14) + w_ph, cy + h_ph // 2]
    draw.rounded_rectangle(ph_box, radius=max(8, s // 26), fill=(129, 140, 248, 255))
    # Dynamic island notch
    nx = (ph_box[0] + ph_box[2]) // 2
    draw.rounded_rectangle([nx - s // 38, ph_box[1] + s // 48, nx + s // 38, ph_box[1] + s // 30], radius=3, fill=(15, 23, 42, 255))

    # Bidirectional signal arrows / dots in the middle
    for offset_y, color in [(-int(s * 0.04), (52, 211, 153, 255)), (int(s * 0.04), (56, 189, 248, 255))]:
        y_line = cy + offset_y
        draw.line([(pc_box[2] + s // 30, y_line), (ph_box[0] - s // 30, y_line)], fill=color, width=max(4, s // 42))

    return img.resize((size, size), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    make_icon(180).save(WEB_DIR / "apple-touch-icon.png")
    make_icon(192).save(WEB_DIR / "icon-192.png")
    icon512 = make_icon(512)
    icon512.save(WEB_DIR / "icon-512.png")
    icon512.save(
        WEB_DIR / "auralink.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Generated AuraLink PNG & ICO icons in", WEB_DIR)
