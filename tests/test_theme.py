import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "web"
COLORS = set("FAFAFA F0F0F0 FFFFFF F5F5F5 0A0A0A 1A1A1A 6B6B6B 999999 E0E0E0 C8C8C8 B00020 1F7A3F".split())


def test_ui_styles_use_shared_monochrome_palette():
    palette = (ROOT / "phone/palette.css").read_text()
    for path in (ROOT / "style.css", ROOT / "phone/phone.css", ROOT / "phone/palette.css"):
        text = path.read_text()
        colors = set(re.findall(r"(?<![\w#])#([0-9a-f]{3,8})(?![\w-])", text, re.I))
        assert {value.upper() for value in colors} <= COLORS
        assert not re.search(r"gradient\(|backdrop-filter|text-shadow", text)
    assert "#0A0A0A" in palette and "outline-offset: 2px" in palette
    assert "/phone/palette.css" in (ROOT / "index.html").read_text()
    assert "/phone-static/palette.css" in (ROOT / "phone/index.html").read_text()
    css = (ROOT / "phone/phone.css").read_text()
    for rule in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"hsl\(", rule[2]):
            assert rule[1].strip().startswith("#apps-panel ")
    assert ".catalog-icon img { filter: grayscale" not in css
