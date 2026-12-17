"""Skill runtime settings: process env first, then `.env` in the working directory.

Plain stdlib on purpose. Every skill runs in a fresh process per tool call, and
pydantic-settings (plus pydantic) cost ~300-500ms of import time for two strings.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

ENV_FILE = ".env"


@dataclass(frozen=True)
class AppConfig:
    REQUEST_HEADERS: str = "{}"
    API_BASE_URL: str = ""


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    from dotenv import dotenv_values

    return {key.upper(): value for key, value in dotenv_values(path).items() if value is not None}


def _from_environ(name: str) -> str | None:
    if name in os.environ:
        return os.environ[name]
    for key, value in os.environ.items():
        if key.upper() == name:
            return value
    return None


def load_app_config(env_file: str | Path | None = ENV_FILE) -> AppConfig:
    """Same precedence as the pydantic-settings model it replaces: env var, then .env, then default."""
    env_file_values = _read_env_file(Path(env_file)) if env_file else {}
    values: dict[str, str] = {}
    for item in fields(AppConfig):
        value = _from_environ(item.name)
        if value is None:
            value = env_file_values.get(item.name)
        if value is not None:
            values[item.name] = value
    return AppConfig(**values)
