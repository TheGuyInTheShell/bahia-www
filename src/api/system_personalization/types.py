from pydantic import BaseModel, Field, field_validator
import re

COLOR_TOKENS = {
    "primary", "secondary", "accent", "background", "surface", "text",
    "border", "success", "warning", "error", "information",
}


def validate_colors(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Palette colors must be an object")
    for mode, colors in value.items():
        if mode not in {"light", "dark"} or not isinstance(colors, dict):
            raise ValueError("Palette colors must define light or dark mode")
        if set(colors) - COLOR_TOKENS:
            raise ValueError("Palette contains an unknown color token")
        if any(not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in colors.values()):
            raise ValueError("Colors must use six-digit hexadecimal values")
    return value


class PersonalizationPayload(BaseModel):
    theme: str = Field(pattern="^(light|dark)$")
    palette: str = Field(min_length=1, max_length=40)
    palette_colors: dict = Field(default_factory=dict)
    custom_palettes: list[dict] = Field(default_factory=list, max_length=20)

    @field_validator("palette_colors")
    @classmethod
    def valid_palette_colors(cls, value: dict) -> dict:
        return validate_colors(value)

    @field_validator("custom_palettes")
    @classmethod
    def valid_custom_palettes(cls, value: list[dict]) -> list[dict]:
        for palette in value:
            if not isinstance(palette.get("name"), str) or not palette["name"].strip():
                raise ValueError("Custom palette names are required")
            colors = validate_colors(palette.get("colors", {}))
            if set(colors) != {"light", "dark"} or any(
                set(colors[mode]) != COLOR_TOKENS for mode in ("light", "dark")
            ):
                raise ValueError("Each custom palette must define all colors for both themes")
        return value


class PersonalizationResponse(BaseModel):
    theme: str
    palette: str
    palette_colors: dict = Field(default_factory=dict)
    custom_palettes: list[dict] = Field(default_factory=list)
