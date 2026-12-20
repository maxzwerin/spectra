"""Local configuration for Spectra.

Copy this file to config.py and edit the values below. Keep config.py private:
calendar feed URLs can grant access to the calendars they represent.
"""

# ---------------------------------------------------------------------------
# Calendar data
# ---------------------------------------------------------------------------

# How often to check the calendar feeds. Checks use conditional HTTP
# requests (ETag/Last-Modified), so an unchanged calendar costs a small
# header round-trip rather than a full download+re-render — this can
# safely be set much lower (e.g. 1) if you want near-real-time updates.
CHECK_INTERVAL_MINUTES = 15

# How long to wait before retrying after a failed update.
RETRY_INTERVAL_SECONDS = 60

# Network timeout for each calendar feed request.
REQUEST_TIMEOUT_SECONDS = 30

# Number of days shown, starting with today.
DAYS_TO_SHOW = 4

# Calendar feed colours: black, green, blue, red, yellow.
# Add one dictionary per calendar. The URL is the private iCal feed URL.
ICS_FEEDS = [
    # {"name": "Work", "url": "https://example.com/calendar.ics", "color": "blue"},
    # {"name": "Family", "url": "https://example.com/family.ics", "color": "red"},
]

# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

CLOCK_24H = False

# Optional physical frame in inches. Set to None to use the full display.
FRAME_SIZE = (5, 7)
FRAME_ORIENTATION = "landscape"  # "landscape" or "portrait"

# Spectra 6 refresh speed: "NORMAL", "MEDIUM", or "FAST".
# Faster modes can reduce colour saturation. Drivers without speed controls
# ignore this setting and use their built-in default.
INKY_REFRESH_SPEED = "NORMAL"

# When only one or two day columns actually changed (for example a single
# event was added), redraw just those columns instead of the whole display.
# Needs inky >= 2.7.0 and a Spectra 6 panel (Inky Impression); other
# displays, or an older inky library, automatically fall back to a full
# refresh, so it's safe to leave this on.
#
# Note: a partial refresh takes exactly as long as a full one of the same
# size — the panel's physical refresh time doesn't depend on how much area
# changes. The actual speed win comes from PARTIAL_REFRESH_SPEED below; a
# partially-refreshed area also looks slightly paler until the next full
# refresh, which happens automatically once a day.
PARTIAL_REFRESH_ENABLED = True

# Refresh speed used only for a partial refresh (see above); independent of
# INKY_REFRESH_SPEED, which still applies to full refreshes. FAST is
# quickest but dulls colours (greens especially) more than MEDIUM; since a
# partial refresh's colours get refreshed properly at the next full
# refresh anyway, FAST is a reasonable default for infrequent small changes.
PARTIAL_REFRESH_SPEED = "FAST"

# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

# Maximum lines in event titles. The compact layout is tried if needed.
EVENT_MAX_LINES = 2
EVENT_COMPACT_MAX_LINES = 1

# ---------------------------------------------------------------------------
# Hardware button
# ---------------------------------------------------------------------------

REFRESH_BUTTON_ENABLED = True
REFRESH_BUTTON_GPIO = 5  # BCM GPIO number; this is Inky button A on 7.3" models.
GPIO_DEBOUNCE_MS = 50
