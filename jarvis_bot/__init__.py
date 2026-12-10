"""Adesuwa desktop assistant.

A Python/Qt desktop assistant. Heavy work runs on worker threads; Qt widgets
are only ever touched on the Qt thread through signals defined by the UI layer.
"""

__version__ = "0.1.0"
APP_NAME = "Adesuwa"
WAKE_WORDS = ("adesuwa", "adesuwa assistant", "hey adesuwa")
