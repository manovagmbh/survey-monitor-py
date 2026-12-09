"""MANOVA email branding taken from the supplied letter and signature documents."""

from base64 import b64encode
from importlib.resources import files


LOGO_CID = "manova-logo@survey-monitor"
SUPPORT_EMAIL = "support@manova.at"
BRAND = {
    "green": "#007B45",
    "red": "#A32626",
    "ink": "#131024",
    "paper": "#F5F5F3",
    "sage": "#70B4A0",
    "muted": "#605E5C",
    "border": "#E1DFDD",
    "body_font": "Lato, Arial, Helvetica, sans-serif",
    "heading_font": "'Inria Serif', Georgia, 'Times New Roman', serif",
}


def logo_bytes() -> bytes:
    return files("survey_monitor").joinpath("assets/manova-logo.png").read_bytes()


def logo_data_uri() -> str:
    """Self-contained previews; the SES MIME message uses an inline CID image."""
    return "data:image/png;base64," + b64encode(logo_bytes()).decode("ascii")
