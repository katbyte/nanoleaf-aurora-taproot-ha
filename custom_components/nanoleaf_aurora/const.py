"""Names and numbers the integration shares."""

from typing import Final

DOMAIN: Final = "nanoleaf_aurora"
# Home Assistant's own Nanoleaf integration, which this one builds on: it pairs with a controller and has its light, and this one adds the rest
CORE_DOMAIN: Final = "nanoleaf"

# the one model this is for: the original Aurora Light Panels
MODEL: Final = "NL22"

PORT: Final = 16021

# kept by entries from before this built on the Nanoleaf integration, when it paired with a controller itself
CONF_DEVICE_NAME: Final = "device_name"

# the triangle of panels, from the card's script, given once to the Nanoleaf integration's light for a controller
ICON: Final = "nanoleaf-aurora:panels"
CONF_ICON_GIVEN: Final = "icon_given"

# how often the whole state is read; changes arrive as they happen in between
POLL_SECONDS: Final = 60
FIRMWARE_SECONDS: Final = 3600

# where backups and the scene library live, under the config folder
DATA_DIR: Final = "nanoleaf_aurora"
BACKUPS_DIR: Final = "backups"
SCENES_DIR: Final = "scenes"

# the names a controller reports as running when no saved scene is
EFFECT_STATIC: Final = "*Static*"
EFFECT_DYNAMIC: Final = "*Dynamic*"
EFFECT_SOLID: Final = "*Solid*"
RESERVED_EFFECTS: Final = (EFFECT_STATIC, EFFECT_DYNAMIC, EFFECT_SOLID)

# the card, served by the integration so there is nothing else to install
CARD_URL: Final = "/nanoleaf_aurora/nanoleaf-aurora-card.js"
CARD_FILE: Final = "nanoleaf-aurora-card.js"

# the page with every controller's card: its address, the element in the card's script that draws it, and its name in the sidebar
PAGE_PATH: Final = "nanoleaf-aurora"
PAGE_ELEMENT: Final = "nanoleaf-aurora-panel"
PAGE_TITLE: Final = "Nanoleaf Aurora"

SIGNAL_EVENT: Final = "nanoleaf_aurora_event_{}"
# a controller was set up or taken down, so what the card follows has changed
SIGNAL_CONTROLLERS: Final = "nanoleaf_aurora_controllers"
