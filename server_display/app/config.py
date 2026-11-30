"""Application settings using Pydantic BaseSettings."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application configuration loaded from env vars or CLI."""

    # Database
    db_path: Path = Path("inventory.sqlite")

    # Server
    host: str = "0.0.0.0"
    port: int = 8000

    # SDS files root directory
    sds_root: Path = Path(__file__).parent.parent  # server_display/

    # Metrics database
    metrics_db: Path = Path(__file__).parent.parent / "metrics.sqlite"

    # Edit mode
    edit_password: str = ""

    # Read protection (optional - empty = public access)
    read_password: str = ""

    # Base des URLs encodees dans les QR (ex. http://<serveur>/inventaire/).
    # Vide = le navigateur utilise l'URL de la page : suffisant si on l'ouvre deja par le
    # nom que les telephones resolvent sur le Wi-Fi local.
    qr_base_url: str = ""

    # Compteur de visiteurs. X-Forwarded-For n'est cru que si la requete vient d'un de ces
    # proxys (liste separee par des virgules) : sinon n'importe quel client fabrique des IP.
    # Derriere nginx qui se connecte avec une autre IP que le loopback, la poser ici
    # (TRUSTED_PROXIES=...). Sans effet fatal si faux : le cookie visitor_id reste la cle.
    trusted_proxies: str = "127.0.0.1,::1"
    # IP jamais comptees comme visiteurs (en plus du loopback, de 169.254.* et de 'testclient').
    ignored_ips: str = ""

    # Rate limiting
    rate_limit: int = 60  # requests per minute per IP

    # Backup settings (only used if edit_password is set)
    backup_dir: Path = Path(__file__).parent.parent / "backups"
    backup_keep: int = 7

    # Upload limits
    max_upload_size: int = 1024 * 1024 * 1024  # 1 GB
    max_sds_size: int = 100 * 1024 * 1024  # 100 MB

    # Allowed video extensions
    allowed_video_ext: set[str] = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"}

    class Config:
        env_prefix = ""
        case_sensitive = False

    @property
    def editing_enabled(self) -> bool:
        return bool(self.edit_password)

    @property
    def read_protected(self) -> bool:
        return bool(self.read_password)


# Global settings instance - initialized by main.py or run.py
settings: Optional[Settings] = None


def init_settings(**kwargs) -> Settings:
    """Initialize settings with optional overrides."""
    global settings
    settings = Settings(**kwargs)
    return settings


def get_settings() -> Settings:
    """Get current settings, initializing with defaults if needed."""
    global settings
    if settings is None:
        settings = Settings()
    return settings
