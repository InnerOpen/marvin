"""
This module defines Pydantic schemas for application-level "about" information
within the Marvin application.

These schemas are typically used as response models for public or user-facing
endpoints that provide general details about the application, its version,
theme, and certain configuration statuses.
"""

from marvin.schemas._marvin import _MarvinModel  # Base Pydantic model for Marvin schemas


class LoginInfo(_MarvinModel):
    """Public login page configuration — no auth required."""

    oidc_enabled: bool = False
    oidc_provider_name: str = "OAuth"
    oidc_auto_redirect: bool = False
    allow_signup: bool = False
    is_demo: bool = False  # Demo mode seeds sample users; the login page shows their credentials only then.
    environment_label: str = ""  # e.g. "DEV"; empty in production. The UI badges non-production instances with it.


class AppInfo(_MarvinModel):
    """
    Schema for general, publicly accessible application information.
    """

    production: bool  # Indicates if the application is running in production mode.
    version: str  # The current version of the application (e.g., "1.0.0", "develop").


class AppTheme(_MarvinModel):
    """
    Schema defining the complete color system for the application's light and dark themes.
    Includes background, surface, text, border, and accent colors.
    Actual color values are defined in core/settings/theme.py
    """

    # Light theme - Background & Surface
    light_bg: str
    light_panel: str
    light_panel_secondary: str

    # Light theme - Text & Borders
    light_text: str
    light_text_muted: str
    light_border: str

    # Light theme - Accent Colors
    light_primary: str
    light_accent: str
    light_secondary: str
    light_success: str
    light_info: str
    light_warning: str
    light_error: str

    # Dark theme - Background & Surface
    dark_bg: str
    dark_panel: str
    dark_panel_secondary: str

    # Dark theme - Text & Borders
    dark_text: str
    dark_text_muted: str
    dark_border: str

    # Dark theme - Accent Colors
    dark_primary: str
    dark_accent: str
    dark_secondary: str
    dark_success: str
    dark_info: str
    dark_warning: str
    dark_error: str

    # Note: This model lacks fields like `default_group` and OIDC/OpenAI flags
    # that are present in `marvin.schemas.admin.about.AdminAboutInfo`.
