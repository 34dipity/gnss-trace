---
date: 2026-12-22
status: proposed
---

# Read positions directly from the receiver

## Context

The [DG-PRO1S manual](https://www.bizstation.jp/ja/drogger/DG-PRO1SManual.pdf#page=2) describes a single Bluetooth connection.
The [manufacturer](https://drogger.hatenadiary.jp/entry/2023/01/14/114850) documents a rate of 10 position updates per second at startup.
The receiver advertised a serial port on channel 1 and sent 60 valid position updates in six seconds.

## Decision

Read the paired receiver through a [Python Bluetooth socket](https://docs.python.org/3.12/library/socket.html#socket-families) with `BTPROTO_RFCOMM`.
Draw satellite positions and relative motion locally in GTK.
Keep a bounded track in memory and write coordinates only on explicit export.

## Alternatives

A phone can relay the data over a network.
Direct reception needs only the Linux computer and the powered receiver.
A location service can share fixes between clients but requires configuration.

## Consequences

The viewer holds the only connection until it disconnects.
Revisit the transport if simultaneous clients become necessary.

## Confirmation

Check reception with the receiver, verify loss of signal with a controlled stream and inspect exported track segments across gaps.
