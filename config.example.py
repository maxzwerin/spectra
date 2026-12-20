"""
Copy this file to config.py and edit the values below.
Keep config.py private.
"""

CHECK_INTERVAL_MINUTES = 1
RETRY_INTERVAL_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 30

DAYS_TO_SHOW = 4

# Calendar feed colours: black, green, blue, red, yellow.
# The URL is the **private** iCal feed URL.
ICS_FEEDS = [
    # {"name": "Work", "url": "https://example.com/calendar.ics", "color": "blue"},
    # {"name": "Family", "url": "https://example.com/family.ics", "color": "red"},
]

CLOCK_24H = False

# Optional physical frame in inches. Set to None to use the full display.
FRAME_SIZE = (5, 7)
FRAME_ORIENTATION = "landscape"  # "landscape" or "portrait"

# Spectra refresh speeds: "NORMAL", "MEDIUM", "FAST"
# WARN: Faster modes can reduce colour saturation.
INKY_REFRESH_SPEED = "NORMAL"

PARTIAL_REFRESH_ENABLED = True
PARTIAL_REFRESH_SPEED = "FAST"

EVENT_MAX_LINES = 2
EVENT_COMPACT_MAX_LINES = 1
