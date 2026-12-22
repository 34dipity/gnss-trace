from __future__ import annotations

import gzip
import os
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import mapbox_vector_tile
from pmtiles.reader import Reader

from gnss.viewport import SOURCE_ZOOM, XY, Tile

FILENAME = "japan-20260806.pmtiles"
CREDIT = "Date 2026/08/06 / © OpenStreetMap contributors · ODbL"
MAX_CHUNK = 4 * 1024 * 1024
LAYERS = (
    "water",
    "waterway",
    "building",
    "transportation",
    "place",
    "transportation_name",
    "poi",
)
type Line = tuple[XY, ...]


def archive_path() -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return data / "gnss-trace" / "maps" / FILENAME


@dataclass(frozen=True, slots=True)
class Feature:
    layer: str
    kind: str
    paths: tuple[Line, ...]
    label: str


def _point(value: object, extent: int) -> XY:
    match value:
        case [int(x), int(y)] if max(abs(x), abs(y)) <= 4 * extent:
            return x / extent, y / extent
        case _:
            raise ValueError("Invalid map coordinate")


def _paths(shape: str, coordinates: object, extent: int) -> Iterator[Line]:
    if not isinstance(coordinates, list):
        raise ValueError("Missing map coordinates")
    match shape:
        case "Point":
            # Some place names have anchors many tiles outside their region.
            match coordinates:
                case [int(x), int(y)] if not (0 <= x < extent and 0 <= y < extent):
                    return
            yield (_point(coordinates, extent),)
        case "LineString" if len(coordinates) >= 2:
            yield tuple(_point(p, extent) for p in coordinates)
        case "Polygon" | "MultiLineString" | "MultiPolygon" | "MultiPoint":
            child = "LineString" if shape == "Polygon" else shape.removeprefix("Multi")
            for item in coordinates:
                yield from _paths(child, item, extent)
        case _:
            raise ValueError("Invalid map feature")


def features(layers: object) -> Iterator[Feature]:
    if not isinstance(layers, dict):
        raise ValueError("Invalid vector tile")
    for layer in LAYERS:
        if layer not in layers:
            continue
        match layers[layer]:
            case {"extent": int(extent), "features": list(items)} if extent > 0:
                pass
            case _:
                raise ValueError("Invalid layer")
        for item in items:
            match item:
                case {
                    "geometry": {"type": str(shape), "coordinates": coords},
                    "properties": dict(props),
                }:
                    kind = str(props.get("class", ""))
                    label = str(props.get("name:ja") or props.get("name") or "")
                    label = label.partition(";")[0].strip()
                    if layer in {"poi", "place", "transportation_name"}:
                        if not label or len(label) > 22 or not label.isprintable():
                            continue
                        if layer == "poi" and kind not in {
                            "railway",
                            "park",
                            "hospital",
                            "school",
                            "attraction",
                        }:
                            continue
                    elif props.get("brunnel") == "tunnel" or props.get("indoor"):
                        continue
                    paths = tuple(_paths(shape, coords, extent))
                    if paths:
                        yield Feature(layer, kind, paths, label)
                case _:
                    raise ValueError("Invalid geometry")


@lru_cache(maxsize=12)
def read_tile(path: Path, tile: Tile) -> tuple[Feature, ...]:
    with path.open("rb") as archive:

        def read(offset: int, length: int) -> bytes:
            if not 0 < length <= MAX_CHUNK:
                raise ValueError("Invalid map block length")
            archive.seek(offset)
            data = archive.read(length)
            if len(data) != length:
                raise ValueError("Truncated map block")
            return data

        header = read(0, 127)
        # The archive uses gzip for both directories and Mapbox vector tiles.
        if header[:8] != b"PMTiles\x03" or header[97:102] != bytes(
            (2, 2, 1, 0, SOURCE_ZOOM)
        ):
            raise ValueError("Unsupported map archive")
        data = Reader(read).get(tile.zoom, tile.x, tile.y)
    if data is None:
        return ()
    with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
        raw = stream.read(MAX_CHUNK + 1)
    if len(raw) > MAX_CHUNK:
        raise ValueError("Oversized vector tile")
    return tuple(
        features(mapbox_vector_tile.decode(raw, default_options={"y_coord_down": True}))
    )
