# Explicitly synthetic raster example (not a hidden case)

This example uses only invented data: a 900×360 PNG flow diagram whose middle
node reads `MAPs signaling` (a deliberate typo), supplied corrections
`MAPs → MMPs`, language mode `en`. It demonstrates the deterministic raster
route; it contains no real test-case content.

Plan (`label_plan.json`, coordinates measured on the synthetic image):

```json
{
  "case_id": "synthetic-demo",
  "language_mode": "en",
  "font": {"size_px": 26, "min_size_px": 16, "file": "RESOLVED_TTF"},
  "labels": [{
    "id": "node2-typo",
    "expected_old": "MAPs signaling",
    "lines": ["MMPs signaling"],
    "languages": ["en"],
    "box": [361, 163, 198, 34],
    "align": "center",
    "color": "auto",
    "background": {"mode": "sample"}
  }]
}
```

Run:

```sh
python scripts/raster_label_editor.py --plan label_plan.json \
  --source original.png --output figure.png --check labels_check.json
```

What happens: the editor covers only the typo box with the node fill sampled
around it, redraws `MMPs signaling` in the estimated original glyph color at
26 px (shrinking toward 16 px only if needed), and writes `labels_check.json`
whose `preservation` section reports a byte-level diff of every pixel outside
the label box — `max_abs_diff_outside_boxes: 0` proves the arrows, the other
two nodes, and the title are untouched. Open `figure.png`, confirm the new
text reads exactly `MMPs signaling` with no overlap, then record the readback:

```sh
python scripts/raster_label_editor.py --confirm-visual --check labels_check.json
```

A `delete` variant (remove an authorized footnote) uses `"action": "delete"`
with no `lines`; a long-title variant splits the supplied title into two
`lines` within the same box. A bilingual label supplies both given strings in
`lines` with `languages: ["zh", "en"]` and renders two lines by default; a
case-specified `separator` joins them inline instead.
