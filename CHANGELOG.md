# Changelog

## 0.1.0 — unreleased

- First version: Elero roller shutters on an Elero Centero Home hub as covers, with open, close and stop, their state as the hub reports it, and an assumed end position while the hub hasn’t reported it yet.
- The hub is read every 15 minutes while nothing moves (adjustable under **Configure**), and more often right after a command, until it reports where the shutter stopped.
- Name your shutters while adding the hub, and later under **Configure**. Change the IP address or password with **Reconfigure**.
- **Run a hub action** runs an action stored on the hub, such as an intermediate position.
- A shutter you remove from the hub can be deleted from its device page.
