# Using `GNSS Trace`

## Try the demo

Follow the [installation instructions](../README.md#installation) and start the demo.
The demo simulates a track near Tokyo Station, satellite signals, and both clocks.
It runs without a receiver, an internet connection, or a map download.

```sh
"$HOME/.local/bin/gnss-trace" --demo
```

To compare positions, select **Mark**.
The square marks the saved position.
The circle follows the simulated receiver.

![The demo shows a track on a grid, a sky plot with 16 satellites, and a graph of signal strength.](images/position-demo.png)

## Connect a receiver

Power the receiver and pair it in Bluetooth settings.
Look for a name such as `DG-PRO1S01`.
The [manual](https://www.bizstation.jp/ja/drogger/DG-PRO1SManual.pdf#page=2) describes the indicator light and the limit of one connection at a time.
Close any phone app that uses the receiver.

From the app menu, open `GNSS Trace`.
To start it from a terminal, run `"$HOME/.local/bin/gnss-trace"`.
The app connects to one paired receiver on channel 1.
To release the receiver, select **Disconnect**.
To resume, select **Connect**.
For either action, press `Ctrl+Shift+B`.

## View a local map

The [Japan snapshot](https://armd-01.sakura.ne.jp/tiles/) covers the entire country in one file of about 1.6 GB.
Downloading the file reveals your IP address and the country you selected to the host.
The app reads the file locally and makes no requests for visible areas.
The app displays a grid if the map is missing, damaged, or lacks features in the visible area.

To install a map on another computer, download [the August 2026 archive](https://armd-01.sakura.ne.jp/tiles/japan-20260806.pmtiles) once or copy the file from local storage.
Run the installer with the path to the file.
The installer checks the SHA-256 digest before installing the map.

```sh
mise x -- just install-map ~/Downloads/japan-20260806.pmtiles
```

The app selects **Offline Map** when it finds the archive.
The map shows the last 60 seconds of positions with north at the top.
Select **In** or **Out** to change the scale.
The keyboard shortcuts are `Ctrl++` and `Ctrl+-`.
Drag the map or focus it and use the arrow keys to pan.
Select **Center** to resume following the receiver.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), August 6, 2026.
The [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/) applies to the map data.

## Compare reception

Watch the sky plot as you move the receiver.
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
Buildings can [block or reflect signals](https://www.gps.gov/gps-accuracy) even when the satellites have favorable geometry.

Select **Stationary** to hold the map still and plot individual fixes.
Use **In** to see the spread in more detail.
After 20 fixes, a cross marks the median coordinates.
The dashed circle covers at least 95 percent of recent positions in the current track segment.
Its radius measures scatter around the median.
It can't tell you how far the median lies from the true position.
Compare a full minute by the window with a full minute under open sky.
The app keeps the speed and coordinates the receiver reported.

The rate uses timestamps from distinct position fixes.
The [receiver](https://www.bizstation.jp/ja/drogger/dg-pro1s_index.html) supports up to 10 Hz for GPS with GLONASS and 18 Hz for a single constellation.
The app leaves receiver settings unchanged.

## Compare clocks

Select **Clocks** or press `Ctrl+2`.
To return to the map, select **Position** or press `Ctrl+1`.
The dial shows [Japan Standard Time](https://www.nict.go.jp/en/sts/jst.html), nine hours ahead of Coordinated Universal Time (UTC).
The dial advances with each displayed fix.
Losing the fix clears the clock readings.
Pausing the demo freezes the simulated readings.

![The clock demo shows Japan Standard Time and the difference between the simulated read time and the fix time over 60 seconds.](images/clock-demo.png)

The [receiver message](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-rmc.htm) supplies the UTC date and time of the fix.
The app converts UTC to [GPS time](https://www.nist.gov/pml/time-and-frequency-division/how-utcnist-related-coordinated-universal-time-utc-international).
The conversion accounts for whole leap seconds since the start of GPS time.
The [week count](https://archive.gps.gov/technical/icwg/IS-GPS-200N.pdf#page=56) starts on January 6, 1980.
The value beside the week counts seconds since the start of that GPS week.

The conversion reads the [leap second list](https://data.iana.org/time-zones/tzdb/leap-seconds.list) from `/usr/share/zoneinfo/leap-seconds.list`.
If the list is missing, invalid, or expired for the fix date, the GPS fields stay blank.
To load a more recent list, reopen the app after updating `tzdata`.
You can still see UTC and Japan Standard Time.
The parser skips a report that explicitly contains the leap second `23:59:60`.

The graph shows the computer time when the app read each complete message minus the fix time.
A positive value means the computer showed a later time.
The difference includes [message delay](https://gpsd.io/gpsd-time-service-howto.html), processing time, and computer clock error.
The graph alone can't tell you how to correct the computer clock.
The app leaves both clocks unchanged.

The statistics cover up to 60 seconds of fixes in the current track segment.
The horizontal axis follows fix time, even when the computer clock steps backward.
The app keeps read times in memory and saves only the receiver timestamps in the track.
The clock view makes no network requests.

## Save a track

The app keeps up to 36,000 fixes in memory.
At 10 updates per second, the buffer holds one hour.
To save the track in GPS Exchange Format (GPX), select **Save GPX** or press `Ctrl+S`.
Choose an unused filename on a local file system that supports hard links.
The file contains coordinates and times.
Closing the window discards the in-memory track.
Keep recordings outside the checkout.
Use [simulated data in public reports](../CONTRIBUTING.md#report-a-problem).

## Development

Install the [test dependencies](../CONTRIBUTING.md#check-a-change) before running the checks.
For lint, types, tests, dependency audits, and mutation inventory checks, run `mise x -- just check`.
To include the proofs and mutation tests, run `mise x -- just verify`.
The tests use Xvfb and a private D-Bus session.
The network isolation tests require Linux user and network namespaces.

For the integer proofs in Docker on Linux x86-64, run `mise x -- just prove`.
The checker translates the return expressions of nine Python functions into [integer formulas](https://smt-lib.org/theories-Ints.shtml).
Both floor division and modulo require positive constant divisors.
[Z3](https://github.com/Z3Prover/z3) must find an input in each domain and rule out a counterexample.
The proofs cover coordinate limits, satellite message groups, the radius rank, and longitude wrapping.
They also cover the conversion from a given atomic time offset and the split into GPS weeks and time of week.
They exclude the contents of the leap second list, clock accuracy, floating-point projection, radio reception, and rendering.

To test single changes in a temporary copy, run `mise x -- just mutate`.
To inspect the selected changes and test scope, run `mise x -- just mutate --list`.
The runner checks the baseline first and starts a separate interpreter for each change.
A surviving change, a test error, or a timeout fails the run.

After installing the map, run `mise x -- just offline`.
The test renders Tokyo Station and the clock display without network access.
To detect attempts to open IPv4 or IPv6 sockets in the demo, the test uses `strace`.
For a connection test, power the paired receiver and run `mise x -- just live`.
Read about the [display](interface.md), [clock comparison](adr/compare-fix-time-at-receipt.md), [Bluetooth connection](adr/receive-nmea-over-bluetooth.md), and [map storage](adr/render-a-national-map-offline.md).
