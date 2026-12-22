# Elegance: one device per load (v3.1)

Version 3.1 changes how an **Elegance** system appears in Home Assistant, the same way version 3.0 did for JetStream. **JetStream is not changed.**

Nothing moves when you update. An existing Elegance panel keeps its current layout until you choose to move it.

## After updating

An Elegance panel looks and works exactly as it did: one device, the same lights, scenes and input switches, the same entity IDs. Two things are new:

- a notice under **Settings → Repairs** that describes the new layout;
- **Move to one device per load** under **Configure** on the panel.

A panel added for the first time with v3.1 starts on the new layout.

If a **Configure** screen shows blank rows or fields with no labels after an update, refresh the browser page (Ctrl+F5) or restart the mobile app. Home Assistant's page keeps an integration's screen text from before the update until it is reloaded.

## What the new layout is

| Thing | Before | After moving |
|---|---|---|
| Each load | a light on the panel device | its own device, linked to the panel. The light keeps its entity ID, name, area and history |
| Each named input (keypad button) | a switch, on while held | an **event entity** named as the input, for presses at the wall, and a **button entity** "Tap" plus the input's name, to press it from Home Assistant |
| Scenes, Sync Clock | on the panel | unchanged |
| A load with no name that a scene or input uses | a disabled light | its own device called "Load 007" (its number). Enabled if its Load Report is on |

Each load device also has a **Load number** entry under Diagnostic, and the panel has a **Stuck input** sensor.

Elegance has no keypads as far as its controller is concerned: every button is a separate input wired to a STAR board. So inputs stay on the panel device, each under the name it has in your `.elg` file. An input can still be given its own area in Home Assistant.

## What stops working when you move

**The input switches are removed.** Anything that uses a `switch.…` entity for an Elegance input (an automation, a script, a dashboard card, a Node-RED flow) stops working and needs to be pointed at the new event or button entity. The move screen lists the switches and the Home Assistant automations and scripts that use them. It cannot see Node-RED flows, dashboards or templates.

Lights and scenes keep their entity IDs. Automations that already use the older "pressed" / "released" device triggers keep working, but those triggers are no longer offered for new automations; use the event entities.

Going back means restoring a backup. Take one first.

## Moving

1. Take a backup.
2. **Settings → Devices & services → Centralite**, then **Configure** on the Elegance panel, then **Move to one device per load**.
3. Read the list. If it shows **Lights that have their own name**, choose which name each of those devices gets (see below). Tick the box and submit.
4. Run **Reconfigure** once (next section), so Home Assistant learns which inputs and loads report.

### Lights that have their own name

A light can carry a name stored on the light itself in Home Assistant: one you typed in, or one left from an older version of this integration. Today that name is what you see. On its own device it would be shown after the device's name, for example "North Garage Light Garage North - Lights".

Each load device holds exactly one light, so after the move the light takes its device's name and has none of its own. The move screen lists every such light with both names and asks once, for all of them:

- **Keep the names they have in Home Assistant** (the default): the device is given the light's name.
- **Use the names from the .elg file**: the light's own name is dropped and the device keeps the file's name.

Entity IDs do not change either way, and any device can be renamed afterwards.

## Reconfigure: re-reading the `.elg`

Use it after the move, and again whenever the panel is reprogrammed: a load, input or scene added or named, or a reporting option changed.

1. Save the configuration in the Elegance programming software.
2. Open the `.elg` file in a text editor and copy all of it.
3. On the Elegance panel's entry, open the menu and choose **Reconfigure**. Paste the text.
4. The next screen lists what is new, what is no longer in the file, what is named differently, and which inputs and loads do not report. New items are added unless you decline them. Items missing from the file are kept unless you tick them for removal. Nothing changes until you tick **Apply these changes**.

Everything is matched by its number. Elegance has no hardware identifier for a load or input, so one that was given a different number in the programming software shows as one missing and one new.

Names you set yourself in Home Assistant are never changed.

## Getting wall presses and load levels into Home Assistant

The panel only announces what it has been told to:

- **An input** reports a press and release only if its **Third Party Spontaneous Output** is set to **Send Data** (Inputs screen in the programming software). Without it, the Tap button still works, but the event entity never fires.
- **A load** reports its level only if **Load Report** is ticked (Loads screen), or DIP switch 5 is on. Without either, Home Assistant only learns the level at the periodic check.

The integration cannot change these; they are set in the programming software and sent to the panel. After an import or a Reconfigure, anything that will not report is listed, and **Configure → Inputs and scenes** shows the same list at any time.

## Using the input entities

- The **event entity** fires `press_start` when the button goes down and `press_end` when it comes up. The panel does not say whether that was a tap or a hold; the two events are simply further apart on a hold. In an automation, pick the input's event entity and use the **Button pressed** trigger.
- It fires for presses **at the wall only**. A press sent from Home Assistant does not fire it, even though the panel reports that press too.
- The **Tap** button presses and releases the input, and the panel does whatever that input is programmed to do.
- Home Assistant also adds its own "has been pressed" trigger for each Tap button. That one is about the button entity being pressed from Home Assistant, not the wall.

## Stuck buttons

Elegance keypad buttons can stick. A stuck button keeps acting, for example ramping a light up and down. If an input has been down for a minute with no release, a notice appears under **Settings → Repairs** naming it, and the panel's **Stuck input** sensor turns on (its `inputs` attribute lists them). Both clear when the button is freed. Use the sensor in an automation or flow if you want a phone notification.

Only inputs with Third Party Spontaneous Output on can be noticed this way.

## Other things on the new layout

- **Configure → Inputs and scenes** lists each input as the programming software shows it (for example `B22 (46)`), what it controls, and each scene's number. It is the file as last read; run Reconfigure if the panel has changed.
- **Delete** on a load's device page removes that load from Home Assistant. Reconfigure offers it again if it is still in the file.
- **Download diagnostics** on the panel entry lists every load and input with what is stored for it.

## Staying on the old layout

The single-device layout keeps working and has no removal date. New features are only added to the new one. If a later major version removes the old layout, that will be announced in Home Assistant well beforehand.

## Tested and not tested

Run on one real Elegance panel (73 loads, 30 named inputs, 22 scenes) before release:

- the move from the single-device layout, including the name choice for lights that had their own name;
- Reconfigure from the `.elg`, with nothing changed in the file;
- a wall press recorded by the input's event entity;
- a Tap from Home Assistant, with the panel's echo of it not recorded as a wall press;
- the stuck-input warning, raised during a long hold and cleared at release.

Not tested on hardware: Reconfigure with real differences in the file (new, missing or renamed items), Delete on a load device, a first-time import on v3.1, and an input wired as a contact (a door sensor).

What was measured on the panel beforehand is in the design notes: one press report and one release report per press however long it is held, no reports for an input with the option off, and the panel reporting presses sent to it. See [the design](../.hermes/plans/2026-12-02_193000-elegance-per-load-devices.md).
