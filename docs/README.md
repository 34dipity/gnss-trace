# Using the receiver

## Connect

On Linux Mint 22, the app uses the system Python interpreter and the desktop Bluetooth service.
To install the runtime packages on a minimal system, run the following command.

```sh
sudo apt install bluez python3-gi python3-gi-cairo gir1.2-gtk-3.0
```

Power the receiver and pair it in Bluetooth settings.
Look for a name such as `DG-PRO1S01`.
The [manual](https://www.bizstation.jp/ja/drogger/DG-PRO1SManual.pdf#page=2) describes the indicator light and the limit of one connection at a time.
Close any phone app that uses the receiver.

In the app menu, open `GNSS Trace`.
The app connects to one paired receiver on channel 1.
To release the receiver, select **Disconnect**.
To resume, select **Connect**.
For either action, press `Ctrl+Shift+B`.
For a simulation without hardware, run `gnss-trace --demo`.

## Compare reception

Watch the sky plot while you move the receiver.
The center represents the point overhead.
The outer circle represents the horizon.
Black dots identify satellites in the fix.
Match the identifiers to the bars below the plot.
For the Global Positioning System (GPS), the prefix is `GP`.
For GLONASS, the prefix is `GL`.

To capture the position and the mean signal level of the four strongest satellites, select **Mark** or press `Ctrl+D`.
If satellite reports are incomplete, the mark saves only the position.
Move the receiver and compare the change in signal level with the distance from the mark.
A stationary receiver can report motion as the position estimate changes.
The trail shows the last 600 fixes with north at the top.

## Save a track

The app keeps up to 36,000 fixes in memory.
At 10 updates per second, the buffer holds one hour.
To save the track in GPS Exchange Format (GPX), select **Save GPX** or press `Ctrl+S`.
Choose an unused filename on a local file system that supports hard links.
The file contains coordinates and times.
Closing the window discards the in-memory track.

## Development

To run the automated checks, use `mise x -- just check`.
For a connection test, power the paired receiver and run `mise x -- just live`.
Read the [display conventions](interface.md) and the [connection decision](adr/receive-nmea-over-bluetooth.md) for the design rationale.
