---
date: 2026-12-22
status: proposed
---

# Render a national map offline

## Context

A street map helps distinguish a moving receiver from a changing position estimate.
Requests for individual tiles disclose the visible area.
The user wants to keep that area private.

## Decision

Provide a separate installation step for the [Japan archive](https://armd-01.sakura.ne.jp/tiles/).
Read the [local tile archive](https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md) and draw [vector features](https://mapbox.github.io/vector-tile-spec/) under the observations.
Keep the app free of network requests for maps, styles, fonts, and updates.

## Alternatives

The grid alone preserves privacy but lacks landmarks.
On-demand tiles save disk space but reveal the area even when the user consents.

## Consequences

The initial download uses about 1.6 GB and identifies Japan as the selected country.
A local snapshot can become stale.
Revisit the choice if the user needs another country or has less free storage.

## Confirmation

Check the local archive in a session without network access.
Test the grid fallback with missing and damaged files.
Compare landmarks and projected positions across zoom levels.
