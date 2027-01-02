# Changelog

## Unreleased

- **Builds on Home Assistant's Nanoleaf integration.** Set that up for each controller: it has the light, and this adds the rest.
- **Signed releases**, each with a record of how it was built. `gh attestation verify` checks a download.

## v0.2.0 (2026-12-21)

- **A Nanoleaf Aurora page in the sidebar.** Every controller's panels, scenes and editor, with a Visit link from the controller's page.
- **The card on the controller's page.** Its panels, scenes and editor, with a Scene list under Controls.

## v0.1.0 (2026-12-20)

- **The panels as a light.** Power, brightness, colour, white, and the controller's scenes as effects.
- **Scene actions.** Back up, restore, copy between controllers, push from the library, rename, delete and paint.
- **Firmware updates.** Every scene is backed up before the controller installs one.
- **Nanoleaf's settings and a changes event.** Orientation, controller buttons, fade and power-cut recovery, plus an event for automations.
- **A card.** The panels drawn where they sit and lit as the scene plays, with a scene editor.
- **A row for the entities card.** `picture` picks its look: `panels`, `colours` or `icon`.
