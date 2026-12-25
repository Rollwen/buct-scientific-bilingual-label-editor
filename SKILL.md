---
name: scientific-bilingual-label-editor
description: Correct scientific figure labels with exact supplied Chinese/English text, symbols and units, and produce readable Chinese-only, English-only, or bilingual layouts while preserving non-target graphics and relations. For raster figures it edits deterministically with Pillow (sampled background cover plus exact Unicode text, byte-level preservation proof outside label boxes); for SVG sources it edits text nodes directly; generative image tools are restricted to background inpainting and never write required text. Delivers the case-required figure, a truthful labels_check.json, and a contract-valid result.json.
---

# Scientific label correction and Chinese–English bilingual layout

## 1. Contract and exact-text ledger come first

Read `/input/case.json`, runtime `task.md`, and `environment/resources.yaml` when present. Use `/app/work` for intermediates and `/app/output` for deliverables. The current `output_contract` determines the required output names, formats, and language version; in this task bank the required artifacts are typically `figure.png` plus `labels_check.json` — write exactly those names. Produce exactly one requested language version: `zh`, `en`, or `bilingual`. Never add an unrequested language figure.

Create `/app/work/label_plan.json` before editing. For each target record `expected_old` (the current text as you read it from the figure), the exact supplied replacement `lines`, the language of each line, the target region (raster pixel box or SVG text id), font requirements, and the allowed layout box. Record non-target objects, arrows, legends, plots, and relations as protected.

**Literal-text rule:** copy the given label/symbol/unit strings exactly as Unicode. Do not autocorrect, translate, simplify, reorder, pluralize, convert units, normalize `µ` to `μ`, replace superscripts with ASCII, or remove scientific qualifiers. Preserve case, spacing, sign, subscripts/superscripts, Greek letters, degree symbols, decimal points, and number–unit pairing. For bilingual labels use the case's language order and separator; if unspecified, Chinese on the first line and English on the second, and record that choice. Change only targets authorized by the case.

## 2. Route A — raster source: deterministic exact-text editing (preferred)

A prompt is not a deliverable, and a generative image model must never write the required text: it misspells exact Unicode and alters non-target pixels. For raster originals, use the included Pillow editor, which covers each authorized old-label box with locally sampled background and draws the exact supplied strings:

```sh
python /skills/weekly-skill/scripts/raster_label_editor.py \
  --plan /app/work/label_plan.json --source /input/original.png \
  --output /app/output/figure.png --check /app/output/labels_check.json
```

If the Skill is mounted differently, resolve scripts relative to the actual `SKILL.md`. Raster plan schema (all values are placeholders; measure coordinates on the actual figure, origin top-left):

```json
{
  "case_id": "CURRENT_CASE_ID",
  "language_mode": "bilingual",
  "font": {"size_px": 26, "min_size_px": 16, "file": "RESOLVED_TTF_OR_TTC", "family": "CASE_FONT"},
  "labels": [{
    "id": "node-2",
    "expected_old": "EXACT_CURRENT_TEXT_AS_READ",
    "lines": ["EXACT_GIVEN_CHINESE", "EXACT_GIVEN_ENGLISH"],
    "languages": ["zh", "en"],
    "box": [340, 160, 200, 44],
    "align": "center",
    "color": "auto",
    "background": {"mode": "sample"},
    "padding": 4,
    "grow_px": 0,
    "line_spacing": 1.25
  }]
}
```

- `box` = `[x, y, width, height]` of the old label's tight text area, measured from the actual image. Cover only the authorized label area: never let a box swallow node borders, arrows, data, or other labels; the editor refuses overlapping label boxes and boxes outside the canvas.
- `background.mode`: `sample` (median ring color around the box — right for flat node fills and plain backgrounds), `solid` (explicit color), or `none` (draw into empty space without covering).
- `color`: `auto` estimates the original glyph color from the box; prefer explicit `#RRGGBB` when the case specifies one.
- `action: "delete"` (no `lines`) erases an authorized label by covering its box.
- Bilingual labels default to two lines; an explicit case-specified `separator` joins the two supplied lines into one inline label. `separator` is invalid outside bilingual mode or without exactly two lines.
- The editor shrinks text stepwise to `min_size_px` to fit the box, optionally grows the box by `grow_px` into empty space, then reports `fits_box`; it never exceeds the canvas or touches pixels outside the authorized boxes.
- Text too long for one line: split at the case's semantic boundary into multiple `lines` (e.g., a long title as two Chinese lines); never delete scientific qualifiers to make text fit.

If the old label sits on a gradient, texture, or busy graphic where a flat cover would be visible, do **not** cover it flat: call the actual image edit/generate tool with a mask restricted to the label area to inpaint **background only**, save the result to `/app/work`, then run the deterministic editor on that inpainted image with `background.mode: "none"` to draw the exact text. Inspect after every model call; the model must not draw, translate, or alter any text or non-target region.

## 3. Route B — SVG/vector source: direct text editing

When the case supplies editable SVG, use the included deterministic editor; it changes only targeted `<text id="...">` elements and never reserializes the rest of the XML. Plan fields per label: `id`, `expected_old`, `lines`, `languages`, `x`, `y`, `font_size`, `line_height`, `text_anchor`, `font_family`; optional `separator` (same rules as raster), `layout_boxes`, `protected_boxes`, `output_png`, `require_png`. Run:

```sh
python /skills/weekly-skill/scripts/svg_label_editor.py \
  --plan /app/work/label_plan.json --source /app/work/source.svg \
  --output /app/output/CASE_REQUIRED_NAME.svg --audit /app/work/label_audit.json
python /skills/weekly-skill/scripts/label_qc.py \
  --plan /app/work/label_plan.json --source /app/work/source.svg \
  --output /app/output/CASE_REQUIRED_NAME.svg --report /app/work/label_qc.json
```

Only a literal whitespace-delimited `id` identifies a target. The editor refuses missing/duplicate IDs, unexpected old text, invalid lines, source overwrite, and malformed output; it preserves an optional UTF-8 BOM and original line endings. The audit records source `lines` separately from actual `rendered_lines`; it proves non-target **markup** preservation only. Render to PNG when the contract requires it and inspect the render.

## 4. Font fidelity — never deliver unreadable glyphs

Honor `font_rules.json` (family, minimum sizes, weights). Discover runtime fonts with `fc-list` (use `fc-list :lang=zh file` for Chinese) and pass the resolved file via `font.file` or `--font-file`; `fc-match "<family>"` resolves a family to a file. Chinese text requires a CJK-capable font — if none exists, that is a blocking limitation to disclose, never something to ship as boxes. After rendering, open the output figure and verify: every glyph drawn (no tofu/□), correct family impression, size at or above the case minimum unless the plan discloses a shrink, no clipped ascenders/descenders or superscripts.

## 5. Layout without changing scientific relationships

1. Reflow within the original label area first; shrink only to the case minimum, then expand into adjacent empty space (`grow_px` for raster, `x/y`/`layout_boxes` for SVG). Never move nodes, resize data graphics, reroute arrows, rotate, or crop.
2. Keep each number with its unit and each scientific expression intact; break only at supplied semantic or language boundaries; bilingual labels use separate lines unless the case specifies an inline separator.
3. Keep clear padding around text and arrow endpoints; prevent label–label and label–protected-object overlap (the raster editor refuses overlapping label boxes; verify visually against protected objects).
4. Neither language may be omitted or reduced to an illegible footnote.

## 6. Verify actual output and report truthfully in labels_check.json

The editor writes the case-required `labels_check.json` recording, per label: `expected_old`, exact `lines`/`rendered_lines`, languages, box, font file and size used, `fits_box`, background mode/color, and action; plus figure-level results: canvas dimensions unchanged, preservation (`byte-level RGB diff of every pixel outside the authorized label boxes`, `max_abs_diff_outside_boxes`, must be 0), layout flags, and limitations. Then:

1. Open the actual output figure with the image-reading tool. Compare every rendered label against the supplied ledger character by character (units, superscripts, Greek letters, punctuation). Confirm language version, readability, no overlap, and that non-target graphics are unchanged.
2. Only after this visual readback passes, record it:
   `python /skills/weekly-skill/scripts/raster_label_editor.py --confirm-visual --check /app/output/labels_check.json`
   For SVG deliveries, keep the same per-label before/after records from `label_audit.json`/`label_qc.json` in the contract-required check file instead, and record the visual readback honestly.
3. Any unverified, shrunk-below-minimum, or failed item must appear in `limitations`, never be marked passed. Do not claim OCR you did not run or pixel checks you did not perform.

## 7. Write result.json from the current output_contract

Draft `/app/work/result_draft.json` with the current `case_id`, the contract-required fields (`figure`, `labels_check`, and any others the case declares), actual output paths, and truthful status/limitations. Then validate — the validator enforces the case's required fields (including field-spec entries such as `{"type": "path", "required": true}`) and artifact existence, and never invents fields:

```sh
python /skills/weekly-skill/scripts/contract_result.py \
  --case /input/case.json --draft /app/work/result_draft.json \
  --output-root /app/output --output /app/output/result.json --check-artifacts
```

Read the final result and confirm all referenced artifacts exist and are nonempty. If the real contract needs keywords the validator does not support, implement the contract exactly and disclose the validator limitation.

## 8. Boundaries and budget

Only Chinese/English text explicitly supplied by the case is authoritative. No invented translations, terminology, data, labels, units, or extra language versions. No credentials, dependency installation, or binary resources in the Skill package. Use model generation only for background inpainting where deterministic editing cannot preserve the background, and never for required text. Budget guide for the 64-request/900 s envelope: one read of the original to locate boxes, one editor run, one or two readbacks of the output per case; prefer re-running the deterministic editor over repeated generative calls.
