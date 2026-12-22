# Reading the receiver display

## Connection

The [receiver](https://www.bizstation.jp/ja/drogger/DG-PRO1SManual.pdf#page=2) supports one Bluetooth client at a time.
Connect to a paired receiver at launch and keep the disconnect control available during connection.
Show the [recovery action](https://developer.gnome.org/hig/patterns/feedback/placeholders.html) when the receiver has no data.
Distinguish a missing fix from a broken connection.

## Observation

Use a [sky plot](https://docs.novatel.com/Tools/Content/Support/Manage_Web_User_Manual.pdf#page=31) with north at the top and the horizon at the rim.
Link each [signal reading](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-gsv.htm) to its satellite identifier.
Use solid symbols for [satellites in the fix](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-gsa.htm).
Provide [text descriptions](https://docs.gtk.org/gtk3/method.Widget.get_accessible.html) of chart values for screen readers.

The mark sets a local reference for position and the mean of the four strongest signals.
The mean helps compare placements and doesn't measure position accuracy.
Keep the mark when the receiver disconnects.
Save [separate track segments](https://www.topografix.com/gpx/1/1/#type_trksegType) across gaps.

## Controls

Use [short verbs](https://developer.gnome.org/hig/patterns/controls/buttons.html) and [keyboard access](https://developer.gnome.org/hig/guidelines/keyboard.html) for each action.
The local design policy pairs icons with visible labels even outside the header and uses black and white.
Those choices take precedence over the button and [theme recommendations](https://developer.gnome.org/hig/guidelines/ui-styling.html).
Use [relative text sizes](https://developer.gnome.org/hig/guidelines/typography.html) and [stack the plots](https://developer.gnome.org/hig/guidelines/adaptive.html) in narrow windows.
Canceling the [save dialog](https://docs.gtk.org/gtk3/class.FileChooserNative.html) leaves the track available.
Apply the [standard shortcuts](https://developer.gnome.org/hig/reference/keyboard.html) for bookmarking a location, saving, closing, and quitting.
Bind both exit shortcuts to the [window action](https://docs.gtk.org/gtk3/class.ApplicationWindow.html) because each app instance has one window.
Keep the current [text selection](https://docs.gtk.org/gtk3/method.Label.get_selection_bounds.html) stable while the receiver sends new coordinates.
Clear the readout when the fix expires.

Parse the [position report](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-rmc.htm) in degrees and decimal minutes.
Group [satellite reports](https://content.u-blox.com/sites/default/files/documents/u-blox-M10-SPG-5.21_InterfaceDescription_UBXDOC-304424225-20430.pdf#page=31) by talker and signal identifier.
Use the strongest current reading per satellite for the signal comparison.
Keep [exported longitudes](https://www.topografix.com/gpx/1/1/#type_longitudeType) below 180 degrees after rounding.

## Position and movement

Keep north at the top and use one [projection](https://proj.org/en/stable/operations/projections/webmerc.html) for the path and the [tile grid](https://maps.gsi.go.jp/development/siyou.html).
Keep the scale fixed until the user zooms.
Use the [standard zoom keys](https://developer.gnome.org/hig/reference/keyboard.html) and let users pan by [dragging](https://docs.gtk.org/gtk3/class.GestureDrag.html) or using the arrow keys.
Centering the view resumes following the receiver.

The [stationary mode](https://developer.gnome.org/hig/patterns/controls/buttons.html#toggle-buttons) shows the distribution of recent fixes in the current segment.
Draw the smallest circle around the coordinate medians that holds at least 95 percent of the samples.
Use a [rank](https://www.itl.nist.gov/div898/handbook/prc/section2/prc262.htm) so the radius corresponds to an observation.
The radius describes scatter and gives no bound on the error relative to a surveyed point.

Draw the local [map layers](https://openmaptiles.org/docs/schema/) under the path.
Keep [OpenStreetMap attribution](https://www.openstreetmap.org/copyright) and the snapshot date visible with the map.
Show a grid and explain why the map is unavailable.

## Receiver and computer clocks

Use [linked toggle buttons](https://developer.gnome.org/hig/patterns/controls/buttons.html#toggle-buttons) in the header for two modes.
Give each [radio button](https://docs.gtk.org/gtk3/class.RadioButton.html) an icon and a visible noun.
Keep the connection controls outside the [stack](https://docs.gtk.org/gtk3/class.Stack.html).
Provide [keyboard access](https://developer.gnome.org/hig/guidelines/keyboard.html) and text equivalents for the clock face and time plot.
Use an [empty state](https://developer.gnome.org/hig/patterns/feedback/placeholders.html) when the receiver loses its fix.

Use [Japan Standard Time](https://www.nict.go.jp/en/sts/jst.html) for the dial.
Show the [receiver time](https://help.fieldsystems.trimble.com/r780/nmea0183-messages-rmc.htm) in Coordinated Universal Time (UTC).
The Global Positioning System (GPS) uses a [continuous clock](https://www.nist.gov/pml/time-and-frequency-division/how-utcnist-related-coordinated-universal-time-utc-international).
Use the local [leap second list](https://data.iana.org/time-zones/tzdb/leap-seconds.list) to convert UTC to GPS time.
Use the full [GPS week](https://archive.gps.gov/technical/icwg/IS-GPS-200N.pdf#page=56) and seconds since the start of the week.
Hide the conversion when the list expires.

Show the [difference at receipt](adr/compare-fix-time-at-receipt.md) with its sign and units.
Limit the chart to the last minute of the current track segment.
Clear the current time and the chart on loss of a fix.
