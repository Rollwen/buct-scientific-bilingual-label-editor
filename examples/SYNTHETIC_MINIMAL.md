# Explicitly synthetic minimal example

This fictional SVG example demonstrates mechanics only; it is not a benchmark case or prepared answer.

An editable landscape SVG contains text `id="L1"` with old content `Rate (s-1)` and a protected rectangle `id="N1"`. The hypothetical case explicitly supplies the Chinese correction `速率 (s⁻¹)`, the English correction `Rate (s⁻¹)`, bilingual mode in Chinese–English order, and Arial 16 px. It requires one SVG and one PNG, not separate monolingual outputs.

The runtime plan entry is:

```json
{
  "id": "L1",
  "expected_old": "Rate (s-1)",
  "lines": ["速率 (s⁻¹)", "Rate (s⁻¹)"],
  "languages": ["zh", "en"],
  "x": 40,
  "y": 36,
  "font_size": 16,
  "line_height": 20,
  "text_anchor": "start",
  "font_family": "Arial, sans-serif"
}
```

Run `svg_label_editor.py` on a separate output path, render the resulting SVG to PNG, and inspect it. Run `label_qc.py` to check that L1 has exactly the two supplied lines and all markup outside L1, including N1, is unchanged. Add the measured label box and N1's protected box if declared-box QC is useful. Write an honest label audit, then use the actual case contract to create and validate `result.json`.

The superscript `⁻¹` must not degrade to `-1`, and no extra English-only or Chinese-only figure is created. A non-target-markup PASS does not replace rendered overlap inspection.
