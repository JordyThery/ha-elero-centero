# Changelog

## 1.1.1 — 2026-12-23

- Signing in again or using **Reconfigure** now always brings the shutters back, also when you enter the same password or when the password changed while Home Assistant was off.
- Deleting a shutter’s device while the hub can’t be reached is now refused with a clear message instead of an unknown error.

## 1.1.0 — 2026-12-19

- **Shadow position** button for shutters that have a shadow position saved in their motor. Choose them under **Configure**.
- A shutter on its way to its shadow position shows as open (assumed) instead of closed once its end position is assumed, also after a restart.

## 1.0.0 — 2026-12-19

First release.

- Elero roller shutters on an Elero Centero Home hub as covers in Home Assistant, over your local network: open, close and stop, with the state the hub reports (open, closed, opening, closing, stopped part way).
- The hub can take minutes to report that a shutter reached the top or bottom. After 90 seconds of moving, a shutter shows as open or closed until the hub confirms it.
- Gentle on the hub: it’s read every 15 minutes while nothing moves, and more often only right after a command, until the shutter’s end position is in. Shutters moving at the same time share the reads.
- Name your shutters while adding the hub, and change the names, the read interval and the 90 seconds later under **Configure**. Change the IP address or password with **Reconfigure**; your entities stay the same.
- **Run a hub action** runs an action stored on the hub, such as an intermediate position set up in the Centero app.
- A shutter you remove from the hub can be deleted from its device page.
- English and Dutch.
