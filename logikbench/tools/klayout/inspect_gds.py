import hashlib
import json
import os

import pya


gds_path = os.environ["INPUT_GDS"]
expected_top = os.environ["EXPECTED_TOP"]
output_path = os.environ["OUTPUT_JSON"]

layout = pya.Layout()
layout.read(gds_path)
top_cells = layout.top_cells()

if len(top_cells) != 1:
    raise RuntimeError(f"expected one top cell, found {len(top_cells)}")

cell = top_cells[0]
if cell.name != expected_top:
    raise RuntimeError(
        f"expected top cell {expected_top}, found {cell.name}"
    )

bbox = cell.bbox()
if layout.dbu <= 0 or bbox.width() <= 0 or bbox.height() <= 0:
    raise RuntimeError("GDS has invalid units or an empty top-cell bounding box")

layer_shapes = []
shape_count = 0
for layer_index in layout.layer_indices():
    iterator = cell.begin_shapes_rec(layer_index)
    count = 0
    while not iterator.at_end():
        count += 1
        iterator.next()
    if count:
        info = layout.get_info(layer_index)
        layer_shapes.append({
            "layer": info.layer,
            "datatype": info.datatype,
            "shapes": count,
        })
        shape_count += count

if layout.cells() <= 1 or not layer_shapes or shape_count == 0:
    raise RuntimeError("GDS has no usable hierarchy or geometry")

digest_builder = hashlib.sha256()
with open(gds_path, "rb") as f:
    while chunk := f.read(1024 * 1024):
        digest_builder.update(chunk)
digest = digest_builder.hexdigest()

report = {
    "ok": True,
    "top": cell.name,
    "dbu_um": layout.dbu,
    "layout_cells": layout.cells(),
    "bbox_um": {
        "width": bbox.width() * layout.dbu,
        "height": bbox.height() * layout.dbu,
    },
    "direct_instances": cell.child_instances(),
    "nonempty_layers": len(layer_shapes),
    "recursive_shapes": shape_count,
    "layer_shapes": layer_shapes,
    "size_bytes": os.path.getsize(gds_path),
    "sha256": digest,
}

with open(output_path, "w") as f:
    json.dump(report, f, indent=2, sort_keys=True)
    f.write("\n")

print(json.dumps(report, sort_keys=True))
