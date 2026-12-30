"""Tiny shared state of the screen, kept apart to avoid circular imports."""
# i18n: done

from __future__ import annotations

ram_gesamt = 1      # total RAM in bytes; set by Oberflaeche, read by the RAM% column
