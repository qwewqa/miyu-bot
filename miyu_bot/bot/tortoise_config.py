"""Shared database configuration for the bot and the Tortoise CLI."""

import os

TORTOISE_ORM = {
    "connections": {
        "default": os.environ.get("MIYU_DATABASE_URL", "sqlite://miyu.sqlite3"),
    },
    "apps": {
        "models": {
            "models": ["miyu_bot.bot.models"],
            "migrations": "miyu_bot.bot.migrations",
            "default_connection": "default",
        },
    },
}
