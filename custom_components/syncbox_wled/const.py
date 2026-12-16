"""Constants for the Sync Box → WLED integration."""
DOMAIN = "syncbox_wled"

CONF_HOST = "host"
CONF_LED_COUNT = "led_count"
CONF_START_CORNER = "start_corner"
CONF_DIRECTION = "direction"
CONF_SIDE_1 = "side_1"
CONF_SIDE_2 = "side_2"
CONF_SIDE_3 = "side_3"
CONF_SIDE_4 = "side_4"
CONF_OFFSET = "offset"

DDP_PORT = 4048
FPS = 40
IDLE_TIMEOUT = 3.0  # s without box data before we stop sending (WLED resumes its own effect)
STATUS_INTERVAL = 1.0

DEFAULT_SMOOTHING = 0.6
DEFAULT_SNAP = 80.0
DEFAULT_BRIGHTNESS = 100.0


def signal_update(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_update"
