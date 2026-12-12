"""Professional anthracite/obsidian & minimal light palettes for FinanceTracker."""

from __future__ import annotations

import re

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

PALETTE_KEYS: tuple[tuple[str, str], ...] = (
    ("bg", "Arka Plan"),
    ("surface", "Üst / Yüzey"),
    ("border", "Kenarlık"),
    ("text", "Ana Metin"),
    ("muted", "İkincil Metin"),
    ("accent", "Altın Vurgu"),
    ("up", "Yükseliş"),
    ("down", "Düşüş"),
)

# Default Dark: Pure Obsidian (Saf Obsidyen) with refined Gold accent
DEFAULT_DARK_PALETTE: dict[str, str] = {
    "bg": "#0B0C0E",
    "surface": "#131519",
    "border": "#22252C",
    "text": "#F3F4F6",
    "muted": "#848B98",
    "accent": "#DEB853",
    "up": "#30C87D",
    "down": "#EA5F5F",
}

# Default Light: Clean Neutral Paper with muted Gold accent
DEFAULT_LIGHT_PALETTE: dict[str, str] = {
    "bg": "#F8F9FA",
    "surface": "#EFF1F4",
    "border": "#DCE0E7",
    "text": "#16181D",
    "muted": "#676F7D",
    "accent": "#A68228",
    "up": "#178F54",
    "down": "#CF4040",
}

PRESET_PALETTES: dict[str, dict[str, object]] = {
    "saf_obsidyen": {
        "label": "Saf Obsidyen",
        "mode": "dark",
        "colors": dict(DEFAULT_DARK_PALETTE),
    },
    "antrasit_altin": {
        "label": "Antrasit Siyah",
        "mode": "dark",
        "colors": {
            "bg": "#111215",
            "surface": "#181A1F",
            "border": "#262932",
            "text": "#F2F4F7",
            "muted": "#8A919E",
            "accent": "#D8B454",
            "up": "#2EC47A",
            "down": "#E85D5D",
        },
    },
    "buzlu_gri": {
        "label": "Koyu Gri",
        "mode": "dark",
        "colors": {
            "bg": "#1C1E24",
            "surface": "#24272F",
            "border": "#343945",
            "text": "#EEF1F5",
            "muted": "#959DAC",
            "accent": "#D4B363",
            "up": "#34C77E",
            "down": "#EC6464",
        },
    },
    "arduvaz": {
        "label": "Arduvaz",
        "mode": "dark",
        "colors": {
            "bg": "#161B22",
            "surface": "#1E252F",
            "border": "#2D3644",
            "text": "#ECF0F5",
            "muted": "#8C98AA",
            "accent": "#D4B15B",
            "up": "#32C47F",
            "down": "#E86161",
        },
    },
    "minimal_acik": {
        "label": "Minimal Açık",
        "mode": "light",
        "colors": dict(DEFAULT_LIGHT_PALETTE),
    },
    "sisli_gri": {
        "label": "Sisli Gri",
        "mode": "light",
        "colors": {
            "bg": "#ECEFF3",
            "surface": "#E2E6EC",
            "border": "#CDD3DC",
            "text": "#1B1F26",
            "muted": "#667080",
            "accent": "#9E7A26",
            "up": "#168E53",
            "down": "#CC4242",
        },
    },
    "kum_beji": {
        "label": "Sıcak Kâğıt",
        "mode": "light",
        "colors": {
            "bg": "#F6F4EF",
            "surface": "#ECE8DF",
            "border": "#DBD5C8",
            "text": "#1E1C18",
            "muted": "#726B5F",
            "accent": "#9F7726",
            "up": "#1B8C52",
            "down": "#C9443F",
        },
    },
    "tas_grisi": {
        "label": "Taş Grisi",
        "mode": "light",
        "colors": {
            "bg": "#F1F2F4",
            "surface": "#E6E8EC",
            "border": "#D1D5DC",
            "text": "#191C21",
            "muted": "#656D7A",
            "accent": "#9B7A2C",
            "up": "#178C54",
            "down": "#CC4343",
        },
    },
}


def is_valid_hex_color(value: object) -> bool:
    """Strictly validate #RRGGBB hex color strings."""
    return isinstance(value, str) and bool(HEX_COLOR_RE.match(value))


def sanitize_palette(raw: object, fallback: dict[str, str]) -> dict[str, str]:
    """Return a clean palette dictionary containing only valid hex colors."""
    result = dict(fallback)
    if not isinstance(raw, dict):
        return result
    for key, _ in PALETTE_KEYS:
        candidate = raw.get(key)
        if is_valid_hex_color(candidate):
            result[key] = candidate.upper()
    return result


def blend_hex(color_a: str, color_b: str, ratio: float = 0.5) -> str:
    """Blend two #RRGGBB colors cleanly (used for subtle hover/separator/pill states)."""
    if not (is_valid_hex_color(color_a) and is_valid_hex_color(color_b)):
        return color_a
    ratio = max(0.0, min(1.0, ratio))
    ra, ga, ba = int(color_a[1:3], 16), int(color_a[3:5], 16), int(color_a[5:7], 16)
    rb, gb, bb = int(color_b[1:3], 16), int(color_b[3:5], 16), int(color_b[5:7], 16)
    r = round(ra * (1.0 - ratio) + rb * ratio)
    g = round(ga * (1.0 - ratio) + gb * ratio)
    b = round(ba * (1.0 - ratio) + bb * ratio)
    return f"#{r:02X}{g:02X}{b:02X}"
