# Upgrading to v3

Version 3 changes how a **JetStream** system appears in Home Assistant. **Elegance is not changed by 3.0;** version 3.1 gives it the same kind of layout, described in [Elegance: one device per load](ELEGANCE_PER_LOAD.md).

Nothing moves when you update. An existing JetStream bridge keeps its current layout until you choose to move it.

## Updating from v2

Version 3 needs **Home Assistant 2026.12 or later**. On an older Home Assistant, the Marketplace (called HACS before Home Assistant 2026.11) does not offer it; stay on v2.0.x, which keeps working but gets no new features.

1. Update Home Assistant to 2026.12 or later.
2. In the Marketplace, update Centralite Lighting, then restart Home Assistant.

After the restart, a JetStream bridge looks and works exactly as it did under v2: the same single device, the same lights, scenes and button switches, the same entity IDs. Two things are new:

- a notice under **Settings → Repairs** that describes the new layout;
- **Move to one device per JetStream unit** under **Configure** on the bridge.

Everything else in this guide (the button entities, adding and removing devices, Reconfigure, the keypad button list, the Device ID entry) applies once a bridge has moved. A JetStream bridge set up new under v3 starts on the new layout and has nothing to move.

## What is different

| | Before (v2) | After moving (v3) |
|---|---|---|
| Devices | One device, the bridge, holding every light and button | One device per physical JetStream unit, linked to the bridge |
| Lights | `light.*` under the bridge | The same `light.*` entities, each on its own device. Entity IDs do not change |
| Keypad buttons | A `switch.*` per button, which stayed "on" after the first tap | An event entity **Button N** (presses at the wall) and a button entity **Tap button N** (press it from Home Assistant) |
| Scenes | `switch.*` under the bridge | Unchanged |
| Adding a device | Remove and re-add the integration | **Configure** → Add a device |

The keypad button switches are the one thing that goes away. If you use them in automations, Node-RED flows or dashboards, those need to point at the new entities after you move.

## Before you move

1. **Take a backup** (Settings → System → Backups). Going back after the move means restoring it.
2. Check whether anything uses the button switches (`switch.…_button_1` and so on) or targets the whole bridge device. The move screen lists the Home Assistant automations and scripts it can find. **It cannot see Node-RED flows, dashboards or templates.**

Things that keep working without any change:

- anything that uses a light or scene by its entity ID;
- automations that use the button device triggers on the bridge;
- anything listening for the `centralite_event` event.

## Moving

1. Go to **Settings → Devices & services → Centralite**, and choose **Configure** on the JetStream bridge.
2. Choose **Move to one device per JetStream unit**.
3. Read the preview. It shows how many devices will be created, the switches that will be removed, and what uses them.
4. Tick the box and submit. The integration reloads once.

Afterwards:

- Each light is on a device named from your JetStream project. A light that had its own area keeps it; the others start in the bridge's area.
- Rename a device or move it to another area from its device page. The light takes its name from the device.
- A light you had renamed yourself keeps your name. To use the device's name instead, turn on **Use device name** in the light's settings.

A notice under **Settings → Repairs** reminds you while a bridge is still on the old layout. The old layout keeps working, but new features are only added to the new one. A later major version will remove the old layout; there is no date for that, and it will be announced in Repairs well beforehand.

## Using the new button entities

- **Button N** (event) records each press at the wall: a single press for a tap, and a long press start and end for a hold. A double tap is two single presses. Use it as an automation trigger: in the automation editor, pick the keypad and choose **Button pressed**, **Button held** or **Button hold ended**. The older triggers under **Device** are offered on the bridge device only, where existing automations use them. A keypad's own **Device** list still shows entries such as "Tap button 1 has been pressed"; Home Assistant adds those for every button entity, and they fire when that button is pressed from Home Assistant, not at the wall.
- **Tap button N** presses the button from Home Assistant. JetStream then does whatever that button is programmed to do. A tap sent this way does not fire the event entity.
- **Hold button N** is off by default. It holds the button for two seconds and releases it, for buttons programmed with a press-and-hold action. Enable it on the device page if you need it.

## Adding, changing and removing devices

After moving, **Configure** offers:

- **Add a device**: the Device ID from JetStream Designer, its type (dimmer, on/off switch, keypad only) and which buttons to add. You can queue several before saving.
- **Add several devices**: one per line, for example `81, dimmer, 1, 3`.
- **Change a device** between dimmer and on/off.
- **Remove a keypad button** or **Remove a scene**, to stop showing one in Home Assistant.
- **Remove a device**, after a confirmation listing what will be deleted. **Delete** in the Device info card on a device's own page does the same.

If you remove a device and later add the same Device ID again, Home Assistant gives its entities their earlier entity IDs back, so anything that used them works again. The device itself is new: it takes the name you enter, or "Device NNN" if you enter none, and its area and any settings you gave the old entities are not restored.

A device must already be programmed in JetStream Designer, with **Send T-Party** on and **Update Third Party** done on the bridge.

## After the JetStream system is reprogrammed

If devices were added, removed or given different Device IDs in JetStream Designer, bring Home Assistant back in line from the project file:

1. In JetStream Designer, save the project (**File → Save As**).
2. In Home Assistant, open the menu of the JetStream bridge entry and choose **Reconfigure**. (A bridge still on the old layout is asked to move first.)
3. Open the `.jts` file in a text editor and paste all of it.
4. Read the comparison. It lists devices whose ID changed, new devices, devices that are not in the file, name and type changes, and the same for scenes.
5. Choose any new devices or scenes you do not want, and any missing ones you want removed.
6. Tick the box to apply.

A device whose Device ID changed keeps its entities, names, area and history. It is recognised by the unit's factory address in the project file, so this works for a bridge set up with v3, or once you have reconfigured from a file one time. Nothing is removed unless you choose it on that screen, and you can decline any new device or scene there.

For a single device, or a unit that was physically replaced, use **Configure → Change a device's ID**.

## Telling keypad buttons apart

Home Assistant names keypad buttons by number: **Button 1**, **Button 2**, **Button 3**. JetStream has no label for a button, only its programming, and a name built from that would go out of date and repeat another device's name.

To see what each button controls, open **Configure → Keypad buttons: what each one controls**. It lists every button with the device or scene the project file says it acts on. If you want a button to carry a meaningful name, rename it yourself on its device page.

The list is the project file as it was last read; the bridge cannot report programming. A bridge set up before this was added shows a dash for each button until you **Reconfigure** from the project file once. Do the same after reprogramming buttons.

## Finding the Device ID Home Assistant is using

Each JetStream device page has a **Device ID** entry under Diagnostic. It is the number JetStream Designer shows as Device ID. If a system is reprogrammed and a device gets a different ID, this is where the old number shows.

For the whole list at once, use **Download diagnostics** in the menu of the bridge entry (or of a device). The file lists every stored device, button and scene number with its name, and the last state seen. It contains no passwords or locations, only the serial port path and the names from your project.

## Lights that do not answer

JetStream is asked for each light's level one at a time after a restart or reload. A unit with a weak radio link may not answer. Its light then keeps the state Home Assistant last knew, until the unit next reports.

## If you tested a 3.0 pre-release

Update to 3.0.0 as usual. A bridge you already moved stays moved, and nothing has to be redone.
