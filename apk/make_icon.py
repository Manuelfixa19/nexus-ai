"""Gera os icones do APK do NEXUS AI a partir do logo do site.

Uso:  python3 make_icon.py
"""
from PIL import Image, ImageDraw, ImageFilter
import os

S = 512
BG_TOP = (13, 21, 34)
BG_BOTTOM = (3, 5, 9)
ACCENT_A = (66, 255, 139)   # verde neon
ACCENT_B = (0, 229, 255)    # ciano

HERE = os.path.dirname(os.path.abspath(__file__))


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def soft_glow(size, center, radius, color, alpha):
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(
        [center[0] - radius, center[1] - radius, center[0] + radius, center[1] + radius],
        fill=color + (alpha,),
    )
    return layer.filter(ImageFilter.GaussianBlur(radius * 0.55))


def vertical_gradient(size, top, bottom, start=0.0, end=1.0):
    grad = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / (size - 1)
        t = max(0.0, min(1.0, (t - start) / (end - start))) if end > start else 0.0
        draw.line([(0, y), (size, y)], fill=lerp(top, bottom, t) + (255,))
    return grad


def main():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # fundo com cantos arredondados
    bg = vertical_gradient(S, BG_TOP, BG_BOTTOM)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=116, fill=255)
    img.paste(bg, (0, 0), mask)

    # brilhos suaves atras do logo
    img = Image.alpha_composite(img, soft_glow(S, (176, 196), 210, ACCENT_A, 55))
    img = Image.alpha_composite(img, soft_glow(S, (360, 330), 200, ACCENT_B, 45))

    # estrela do logo do site (viewBox 24x24), centralizada
    star = [
        (12, 2), (14.2, 7), (19.2, 7.8), (15.4, 11.5), (16.3, 16.8),
        (12, 14.4), (7.7, 16.8), (8.6, 11.5), (4.8, 7.8), (9.8, 7),
    ]
    scale = 24.5
    cx, cy = 256, 268
    ox = cx - 12 * scale
    oy = cy - 9.6 * scale
    pts = [(x * scale + ox, y * scale + oy) for x, y in star]

    # halo da estrela
    halo = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(halo).polygon(pts, fill=ACCENT_A + (230,))
    halo = halo.filter(ImageFilter.GaussianBlur(34))
    img = Image.alpha_composite(img, halo)
    img = Image.alpha_composite(img, soft_glow(S, (cx + 40, cy - 90), 150, ACCENT_A, 90))

    # preenchimento com degradê verde -> ciano
    star_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(star_mask).polygon(pts, fill=255)
    star_grad = vertical_gradient(S, ACCENT_A, ACCENT_B, start=0.16, end=0.82)
    img.paste(star_grad, (0, 0), star_mask)

    # detalhe: estrelinha menor no canto superior direito
    def sparkle(ccx, ccy, r):
        r2 = r * 0.30
        return [
            (ccx, ccy - r), (ccx + r2, ccy - r2), (ccx + r, ccy), (ccx + r2, ccy + r2),
            (ccx, ccy + r), (ccx - r2, ccy + r2), (ccx - r, ccy), (ccx - r2, ccy - r2),
        ]

    sp = sparkle(395, 137, 40)
    sp_halo = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sp_halo).polygon(sp, fill=ACCENT_B + (200,))
    sp_halo = sp_halo.filter(ImageFilter.GaussianBlur(16))
    img = Image.alpha_composite(img, sp_halo)
    sp_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sp_mask).polygon(sp, fill=255)
    img.paste(Image.new("RGBA", (S, S), ACCENT_B + (255,)), (0, 0), sp_mask)

    # borda interna sutil
    border = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        [1, 1, S - 2, S - 2], radius=115, outline=(120, 200, 255, 38), width=2
    )
    img = Image.alpha_composite(img, border)

    # icones por densidade (48dp)
    densities = {
        "drawable-mdpi": 48,
        "drawable-hdpi": 72,
        "drawable-xhdpi": 96,
        "drawable-xxhdpi": 144,
        "drawable-xxxhdpi": 192,
    }
    for folder, size in densities.items():
        out = os.path.join(HERE, "res", folder)
        os.makedirs(out, exist_ok=True)
        img.resize((size, size), Image.LANCZOS).save(os.path.join(out, "ic_launcher.png"), optimize=True)

    # logo grande para a splash
    out = os.path.join(HERE, "res", "drawable-nodpi")
    os.makedirs(out, exist_ok=True)
    img.resize((512, 512), Image.LANCZOS).save(os.path.join(out, "nexus_logo.png"), optimize=True)

    # preview para conferir
    img.save(os.path.join(HERE, "icon-preview.png"), optimize=True)
    print("icones gerados")


if __name__ == "__main__":
    main()
