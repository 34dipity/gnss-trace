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
