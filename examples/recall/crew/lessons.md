# Lessons (synthetic example)

## LS-1: battery drain on old phones
The waveform was redrawn every frame. Redraw only when the audio buffer changes.

## LS-2: a test wrote into the real recordings folder
Tests use temp folders only, and list the real folder before and after.

## LS-3: two copies of the release rule disagreed
One home per fact; everything else cites the ruling id.

## LS-4: timestamps drifted after a time-zone change
Store every timestamp in UTC and convert only for display.

## LS-5: owl recordings clipped at night
The input gain was too high for close owls; cap it.

## LS-6: washed-out colours on a bright screen
Raise the waveform contrast in sunlight.
