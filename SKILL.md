---
name: scientific-bilingual-label-editor
description: Correct scientific figure labels with exact supplied Chinese/English text, symbols and units, and produce readable Chinese-only, English-only, or bilingual layouts while preserving non-target graphics and relations. Use direct SVG text editing when possible, actual image edit/generation tools for raster reconstruction when necessary, runtime label QC, and case-compliant result.json delivery.
---

# Scientific label correction and Chinese–English bilingual layout

## 1. Contract and exact-text ledger come first

Read `/input/case.json`, runtime `task.md`, and `environment/resources.yaml` when present. Use `/app/work` for intermediates and `/app/output` for deliverables. The current `output_contract` determines required output names, image formats, audit fields, and language version.

Create `/app/work/label_plan.json` before editing. For each target record a stable source SVG text ID (or a precise raster region), `expected_old`, the exact supplied replacement `lines`, the language for each line, target object/region, font requirements, and allowed layout box. Also record non-target objects, arrows, legends, plots, and relations as protected.

**Literal-text rule:** copy the given label/symbol/unit strings exactly as Unicode. Do not autocorrect, translate, simplify, reorder, pluralize, convert units, normalize `µ` to `μ`, replace superscripts with ASCII, or remove scientific qualifiers. In particular, preserve case, spacing, sign, subscripts/superscripts, Greek letters, degree symbols, decimal points, and number–unit pairing. Change only targets authorized by the case.

Honor exactly one requested output version: `zh`, `en`, or `bilingual`. Do not produce an extra unrequested language figure. For bilingual labels, use the case's language order and separator; if the case specifies only bilingual mode and no order, use Chinese on the first line and English on the second and record that choice. Only when the case explicitly requires inline bilingual text, add optional `separator` to that label: `lines` must still contain exactly the two supplied source strings in language order, and the editor joins them into one output line. Omit `separator` for the default two-line layout; it is invalid outside bilingual mode, with a newline, or with other than two source lines. Never infer translation from the prompt language or translate a non-target label without a supplied mapping.

## 2. Make actual edits with the safest available route

A prompt is not a deliverable. Every requested figure must be written by an actual SVG/text edit, raster-region edit, or image generate/edit call, then inspected.

### A. SVG/vector source — preferred

Use the included deterministic editor; it changes only targeted `<text id="...">` elements and never reserializes the rest of the XML. Add stable IDs to target labels in a working copy only if necessary, without changing their appearance. Plan schema:

```json
{
  "synthetic": false,
  "language_mode": "bilingual",
  "labels": [{
    "id": "CURRENT_TEXT_ID",
    "expected_old": "EXACT_CURRENT_SOURCE_TEXT",
    "lines": ["EXACT_GIVEN_CHINESE", "EXACT_GIVEN_ENGLISH"],
    "languages": ["zh", "en"],
    "x": 100,
    "y": 40,
    "font_size": 16,
    "line_height": 20,
    "text_anchor": "start",
    "font_family": "CURRENT_CASE_FONT_STACK"
  }],
  "layout_boxes": [{"id": "CURRENT_TEXT_ID", "bbox": [100, 24, 220, 44]}],
  "protected_boxes": [{"id": "CURRENT_NODE_ID", "bbox": [100, 90, 80, 60]}],
  "output_png": "RELATIVE_PNG_WHEN_REQUIRED",
  "require_png": true
}
```

All values above are placeholders; use current-case text and measured coordinates. `layout_boxes`/`protected_boxes` are optional declared geometry checks, not measured glyph bounds. Run:

```sh
python /skills/weekly-skill/scripts/svg_label_editor.py \
  --plan /app/work/label_plan.json --source /app/work/source.svg \
  --output /app/output/CASE_REQUIRED_NAME.svg --audit /app/output/label_audit.json
python /skills/weekly-skill/scripts/label_qc.py \
  --plan /app/work/label_plan.json --source /app/work/source.svg \
  --output /app/output/CASE_REQUIRED_NAME.svg --report /app/output/label_qc.json
```

If the Skill is mounted differently, resolve these scripts relative to the actual `SKILL.md`. The editor refuses missing/duplicate IDs, unexpected old text, invalid lines, source overwrite, and malformed output. Only a literal whitespace-delimited `id` identifies a target; `data-id`, `xml:id`, and similarly named attributes never substitute for it. It preserves an optional UTF-8 BOM and original line endings while writing real Unicode text/tspans. The audit records source `lines` separately from actual `rendered_lines`; QC expects one joined line only for a valid explicit `separator`, otherwise it retains the original line-count rules. Its audit proves non-target **markup** preservation only; it does not claim rendered overlap checking.

### B. Raster source with simple target backgrounds

For exact labels, prefer a runtime SVG composition that embeds the original bitmap unchanged, covers only the authorized old-label boxes with locally sampled background, and places editable SVG text at those boxes. Render that composition to the required PNG using an available renderer. This preserves pixels outside target boxes; disclose that the underlying bitmap is not vectorized. Do not install a renderer or claim the whole figure became editable vector art.

### C. Raster source requiring inpainting/reconstruction

Call the actual environment image edit/generate tool (for example `generate_image` with `reference_images` containing the source). Use a mask/region editor when available. Give the complete prompt: exact target replacement strings, requested language/version and line order, font/size/alignment constraints, precise target region, and “preserve every non-target graphic, color, node, arrow, plot, axis, legend, and relationship unchanged; do not add or translate anything else.” Save the actual returned image to `/app/work` and then the required output path.

For multiple distant labels, prefer separate region edits over regenerating the whole figure. Inspect after each edit because a model can alter unrelated content or misspell exact Unicode. If exact text still fails, use direct text/SVG overlay for labels and restrict generation to background inpainting. Do not claim pixel preservation for an unmasked full-image generation.

## 3. Layout without changing scientific relationships

1. Identify the label's anchor, available whitespace, associated object, and protected arrow/plot regions.
2. Keep each number with its unit and each scientific symbol/expression intact. Break only at supplied semantic/language boundaries; bilingual versions normally use separate lines rather than squeezing both into one baseline.
3. Use the case font and minimum size. Apply a consistent bilingual size hierarchy only if allowed; neither language may be omitted or rendered as a vague illegible footnote.
4. First reflow within the existing label box. If necessary, expand into nearby empty space or adjust only the target label's x/y. Do not move nodes, resize data graphics, reroute arrows, rotate the figure, crop, or change canvas orientation unless the case explicitly permits it.
5. Keep clear padding around text and arrow endpoints. Prevent label–label and label–protected-object overlap. Do not abbreviate a long scientific qualifier to make it fit.
6. Render the final SVG/composition to PNG when required and inspect at full size. Check clipped glyphs, wrong fallback fonts, overlapping tspans, baselines, margins, and unintended non-target changes. Correct and rerender until clean.

## 4. Verify actual output and report truthfully

Read final SVG text and open the actual PNG/image with the image-reading tool. Verify every target against the supplied ledger character by character, including units and superscripts. Confirm only the requested language version exists, all labels are readable, and non-target scientific graphics/relations remain unchanged.

For SVG, require `label_qc.py` to pass exact line and non-target-markup checks. For raster, use OCR only if an available tool actually ran; otherwise record visual verification honestly and do not call it OCR. If pixel comparison is possible, compare outside the authorized edit regions. A prompt or audit plan alone is not verification.

Update `/app/output/label_audit.json` with actual per-label source/output, exact expected/observed text where machine-readable, language mode, layout inspection status, non-target check method, and limitations. Preserve the editor's deterministic fields when using it. Any unverified or failed item must be disclosed, not marked PASS.

## 5. Write result.json from the current output_contract

Draft `/app/work/result_draft.json` with the current `case_id`, actual output/audit paths, every mandatory contract field, and truthful status/limitations. Do not reuse synthetic field names when the case differs. Then run:

```sh
python /skills/weekly-skill/scripts/contract_result.py \
  --case /input/case.json --draft /app/work/result_draft.json \
  --output-root /app/output --output /app/output/result.json --check-artifacts
```

Read the final result and confirm all referenced artifacts exist and are nonempty. The validator supports common JSON-Schema subsets but never invents missing fields. If the real contract needs unsupported keywords, implement the contract exactly and disclose the validator limitation rather than forcing a generic result template.

## Boundaries

Only Chinese/English text explicitly supplied by the case is authoritative. No invented translations, terminology, data, labels, units, or extra language versions. No credentials, dependency installation, binary resources in the Skill package, or fabricated visual/OCR/pixel checks. Use model generation only where direct exact-text editing cannot accomplish the authorized correction.
