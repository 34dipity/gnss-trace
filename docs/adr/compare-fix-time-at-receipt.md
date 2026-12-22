---
date: 2026-12-22
status: proposed
---

# Compare fix time at receipt

## Context

The receiver supplies [the time of a fix](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-rmc.htm) over Bluetooth.
The computer reads the fix later.
[Message latency](https://gpsd.io/gpsd-time-service-howto.html) can vary even with a steady receiver clock.

## Decision

Watch the socket for [readable data](https://docs.gtk.org/glib/func.io_add_watch.html).
Sample the computer clock after each read and before parsing.
Pair each fix with the read that completed its sentence.
Subtract the fix time from the computer time for display.
Use fix timestamps to place observations on the time axis.

## Alternatives

The display timer could sample the computer clock, adding up to a display interval under normal load.
A hardware pulse could mark a second more precisely, but the Bluetooth stream provides messages.

## Consequences

The comparison includes clock differences, transport delay, and scheduling delay.
Keep read times in memory only.
Revisit the measurement if a receiver offers a hardware timing signal.

## Confirmation

Split a report across reads and deliver two fixes together.
Check interruption and reconnection.
Verify that a backward step of the computer clock preserves the order of fixes.
