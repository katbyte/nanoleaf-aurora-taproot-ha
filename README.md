# Nanoleaf Aurora (taproot)

[![HACS](https://img.shields.io/badge/HACS-custom-orange)](https://hacs.xyz)
[![License](https://img.shields.io/github/license/katbyte/nanoleaf-aurora-taproot-ha?color=blue)](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/blob/main/LICENSE)
![tests](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/pr-tests.yaml/badge.svg)
![lint](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/pr-lint.yaml/badge.svg)
![hassfest](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/hassfest.yaml/badge.svg)
![CodeQL](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/codeql-analysis.yml/badge.svg)
[![coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/badges/coverage.json)](https://github.com/katbyte/nanoleaf-aurora-taproot-ha/actions/workflows/coverage.yaml)

This integration does not need the taproot program: everything taproot does is built in.

It is for the original Nanoleaf Aurora Light Panels (model NL22), and replaces Home Assistant's own Nanoleaf integration for them. It comes with its own dashboard card.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/card.gif" width="420" alt="The card: a controller's panels drawn where they sit and lit as its scene plays, with its scenes below">

**The card**: your panels drawn where they sit, lit as the scene plays, with every scene on the controller to start, edit, copy, rename and delete.

<img src="https://raw.githubusercontent.com/katbyte/nanoleaf-aurora-taproot-ha/main/docs/rows.gif" width="464" alt="The row in its three looks: the panels lit as the scene plays, the icon going through the scene's colours, and the icon in one colour">

**The row**, for any entities card, in three looks: the panels lit as the scene plays, the icon going through the scene's colours, or the icon in one colour.

## What it adds

- **The panels as a light**, with their scenes as effects, and a button to flash them.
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

## Install

1. In HACS, add this repository as a custom repository of type Integration, then download **Nanoleaf Aurora (taproot)**.
2. Restart Home Assistant.
3. A controller on the network shows up under Settings → Devices & services. Otherwise add **Nanoleaf Aurora (taproot)** and give its address.
4. When asked, hold the controller's power button for 5 to 7 seconds, until its light flashes.

If Home Assistant's own Nanoleaf integration has the same controller, delete it there. A repair says so if both have it.

## The card

Add **Nanoleaf Aurora** from the card picker, or:

```yaml
type: custom:nanoleaf-aurora-card
entity: light.main_top_leaf
rows: 6
```

The card is served by the integration, so there is no resource to add.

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
