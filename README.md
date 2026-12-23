# Nanoleaf Aurora (taproot)

<!-- ha-marketplace:exclude-start -->
[![License](https://img.shields.io/github/license/katbyte/nanoleaf-aurora-taproot-ha?color=blue)](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/blob/main/LICENSE)
![tests](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/pr-tests.yaml/badge.svg)
![lint](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/pr-lint.yaml/badge.svg)
![hassfest](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/hassfest.yaml/badge.svg)
![CodeQL](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/codeql-analysis.yml/badge.svg)
[![coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/badges/coverage.json)](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/coverage.yaml)
<!-- ha-marketplace:exclude-end -->

This integration does not need the taproot program: everything taproot does is built in.

It is for the original Nanoleaf Aurora Light Panels (model NL22). It works on its own, or beside Home Assistant's Nanoleaf integration, adding to it. It comes with its own dashboard card.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/card.gif" width="420" alt="The card: a controller's panels drawn where they sit and lit as its scene plays, with its scenes below">

**The card**: your panels drawn where they sit, lit as the scene plays, with every scene on the controller to start, edit, copy, rename and delete.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/rows.gif" width="464" alt="The row in its three looks: the panels lit as the scene plays, the icon going through the scene's colours, and the icon in one colour">

**The row**, for any entities card, in three looks: the panels lit as the scene plays, the icon going through the scene's colours, or the icon in one colour.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/editor.png" width="700" alt="The scene editor: the motion, palette and options on the left, and the scene playing on the panels' layout on the right">

**The scene editor**: pick the motion, colours and options, and watch the scene on your own panels' layout before saving.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/device.png" width="700" alt="The controller's device page: its card with the panels and scenes, the light, the scene to play, the changes event, and its settings">

**The controller's page**: its card, with the panels, scenes and editor, beside the light, the scene to play, the changes event, firmware, backups and the settings Nanoleaf's app has.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/page.png" width="700" alt="The Nanoleaf Aurora page: each controller's card side by side, with its panels and scenes">

**A page of its own**, in the sidebar: every controller's panels, scenes and editor, with no dashboard to set up. **Visit** on a controller's page opens it.

## What it adds

- **The panels as a light**, with their scenes as effects, and a button to flash them.
- **A page of its own** in the sidebar, with every controller's card, and a Visit link to it from the controller's page.
- **The card on the controller's page**, and a scene list under its controls, so nothing has to be added to a dashboard.
- **Settings Nanoleaf's app has**: orientation, the controller's buttons, the fade between scenes, and coming back on after a power cut.
- **Firmware updates.** Every scene is backed up before the controller installs one.
- **Scene actions**: back up, restore, copy between controllers, push from the library, rename, delete, show, and keep in the library.
- **Paint**, which holds panels at colours, for status displays.
- **A changes event** for automations, when a scene starts, the power or brightness changes, or the panels are turned, wherever it was done. Nothing polls for it.
- **A card**: the panels drawn where they sit and lit as the scene moves, with the scenes to start, edit, copy, rename and delete.
- **A scene editor** in the card: pick the motion, colours and options, and watch it on your panels' layout before saving.
- **A row** for the entities card, in three looks: the light's own panels lit as the scene moves, its icon going through the scene's colours, or its icon in one colour.
- **Its own icon** for the lights, in the colour of the scene that is playing.

Scenes are handled by taproot's rules. A scene is sent exactly as it was read. The controller is backed up before any write, and the scene is read back after. A different scene of the same name is only replaced when asked.

<!-- ha-marketplace:exclude-start -->
## Install

[![Open this repository in your Home Assistant's Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=katbyte&repository=nanoleaf-aurora-taproot-ha&category=integration)

1. Press the button, or open Settings → Marketplace and add this repository as a custom repository of type Integration. Before Home Assistant 2026.11, the Marketplace is HACS.
2. Download **Nanoleaf Aurora (taproot)**, then restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Set up

1. A controller on the network shows up under Settings → Devices & services. Otherwise add **Nanoleaf Aurora (taproot)** and give its address.
2. When asked, hold the controller's power button for 5 to 7 seconds, until its light flashes.

## With Home Assistant's Nanoleaf integration

A controller can be in both. The Nanoleaf integration keeps its light, and this one adds the rest to the same device page: the card, the scene list and editor, backups, firmware and the settings.

There, this integration's own light and Identify button start switched off, as there would be two of each. Switch its light on, under the page's disabled entities, for what only it does: an icon in the playing scene's colour, a playing scene left to play when it is set again, and a fade back to the brightness it left.

On its own, this integration does it all, light included.

## The card

The **Nanoleaf Aurora** page in the sidebar has a card for every controller. To put one on a dashboard, add **Nanoleaf Aurora** from the card picker, or:

```yaml
type: custom:nanoleaf-aurora-card
entity: light.main_top_leaf
rows: 6
```

The card is served by the integration, so there is no resource to add. Its `entity` is this integration's light, or the Nanoleaf integration's for the same controller.

The card on a controller's page depends on how Home Assistant draws that page. If a release changes it, the card is not shown there, and **Visit** still opens the Nanoleaf Aurora page.

## The row

A row for the entities card, with what is playing under the light's name. `picture` picks its look: the panels, turned and mirrored as the card shows that light, the icon going through the scene's colours, or the icon in one colour.

```yaml
type: entities
entities:
  - type: custom:nanoleaf-aurora-row
    entity: light.main_top_leaf
    name: leaf top
```

Add it in YAML as above. After that, every option is in the dashboard editor: edit the card, then the row's pencil.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/row-form.png" width="650" alt="The row's form in the dashboard editor: the light, the look, name, icon, what is under the name, and the tap action">

| Option | Default | What it does |
| --- | --- | --- |
| `picture` | `panels` | `colours` shows the light's icon going through the scene's colours, and `icon` shows it in one colour. |
| `animate` | `true` | `false` keeps the panels or colours still. |
| `secondary_info` | `scene` | What is under the name: `scene`, `brightness`, `last-changed`, `last-updated`, `entity-id` or `none`. |
| `tap_action` | the light's details | What a tap does, as on Home Assistant's own rows. |
| `name`, `icon` | the light's | |

## Options

Each controller has one, under **Configure** on its entry: **Show the playing scene's colour**. On by default, a light playing a scene takes the scene's colour, so its icon on any dashboard matches. Off, it keeps the last single colour the panels were set to.

The lights' icon is a triangle of panels. Change it in the light's settings like any other.

## Actions

Each action answers with what it did, and takes `dry_run`, which sends nothing and answers with what would have been sent.

```yaml
action: nanoleaf_aurora.copy_scene
data:
  from_device_id: 3f0c…
  scene: kt Northern Lights
  to_device_id: [9a1d…]
  select: true
```

```yaml
action: nanoleaf_aurora.paint
data:
  device_id: [3f0c…]
  panels: {all: "off", "136": ff0000}
  transition: 2
```

Backups go to `nanoleaf_aurora/backups` in the config folder, one dated folder each, in taproot's format. The scene library is `nanoleaf_aurora/scenes`, and has kt Northern Lights built in.

## Tests

The tests run against a fake controller built from a real one's answers, and never touch a real controller.

```sh
pip install -r requirements_test.txt
pytest
```
