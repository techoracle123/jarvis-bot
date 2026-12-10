"""Core (Qt-free) logic for the Adesuwa assistant.

Nothing in this package imports Qt or touches audio hardware at import time so
that the logic can be unit-tested on machines without Qt, microphones, or
displays.
"""
