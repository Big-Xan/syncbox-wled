"""Constants for the Sync Box → WLED integration."""
DOMAIN = "syncbox_wled"

CONF_HOST = "host"
CONF_BOX_IP = "box_ip"  # option: follow only this sync box
CONF_FOLLOW_BOX = "follow_box"  # option: update box_ip when the box gets a new address
CONF_LED_COUNT = "led_count"
CONF_START_CORNER = "start_corner"
CONF_DIRECTION = "direction"
CONF_SIDE_1 = "side_1"
CONF_SIDE_2 = "side_2"
CONF_SIDE_3 = "side_3"
CONF_SIDE_4 = "side_4"
CONF_OFFSET = "offset"
CONF_HUE_HOST = "hue_host"
CONF_HUE_APP_KEY = "hue_app_key"
CONF_HUE_CLIENT_KEY = "hue_client_key"
CONF_HUE_CONFIG = "hue_entertainment_config"
CONF_HUE_OVERRIDES = "hue_overrides"
CONF_MODE = "mode"  # wled: "loop" or "segments"
CONF_SEGMENTS = "segments"
CONF_ENTITIES = "entity_id"
CONF_REGION = "region"
CONF_RATE = "rate"
CONF_TRANSITION = "transition"
CONF_RESTORE = "restore"

SUB_WLED = "wled"
SUB_HUE = "hue"
SUB_LIGHT = "light"
SUB_TWINKLY = "twinkly"

CONF_TREE_MAPPING = "tree_mapping"  # "screen" (whole picture on the tree) or "room"
CONF_MIRROR = "mirror"
CONF_TREE_HEIGHT = "tree_height"

DDP_PORT = 4048
FPS = 40
IDLE_TIMEOUT = 3.0  # s without box data before we stop sending (WLED resumes its own effect)
STATUS_INTERVAL = 1.0

DEFAULT_SMOOTHING = 0.6
DEFAULT_SNAP = 80.0
DEFAULT_BRIGHTNESS = 100.0


def signal_update(entry_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_update"
