#!/usr/bin/env python3
"""Deterministic raster label editor for exact-text figure correction.

Edits a raster figure (PNG) without a generative model: covers each authorized
old-label box with locally sampled background and draws the exact supplied
Unicode replacement text with Pillow. Pixels outside the authorized label
boxes are never touched; the checker proves this by byte-level comparison
against the source outside the boxes.

The script never invents translations, never OCRs, and never asserts the old
text visually; locating boxes and confirming the rendered glyphs remain the
agent's visual duties, recorded honestly in labels_check.json.

Requires: Python + Pillow (both present in the science runtime image).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

SCHEMA = "raster-label-plan/v1"
CHECK_SCHEMA = "labels-check/v1"
VALID_MODES = {"zh", "en", "bilingual"}
VALID_ACTIONS = {"replace", "delete"}


class PlanError(ValueError):
    pass


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_color(value: Any, trail: str) -> tuple[int, int, int] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("#") and len(text) == 7:
            try:
                return (int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))
            except ValueError:
                pass
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            rgb = tuple(int(v) for v in value[:3])
        except (TypeError, ValueError):
            rgb = ()
        if rgb and all(0 <= v <= 255 for v in rgb):
            return rgb  # type: ignore[return-value]
    raise PlanError(f"{trail}: invalid color {value!r}; use '#RRGGBB' or [r,g,b]")


def color_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def require_box(value: Any, trail: str) -> tuple[int, int, int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise PlanError(f"{trail}: box must be [x, y, width, height]")
    try:
        x, y, w, h = (int(v) for v in value)
    except (TypeError, ValueError):
        raise PlanError(f"{trail}: box values must be integers")
    if w <= 0 or h <= 0:
        raise PlanError(f"{trail}: box width/height must be positive")
    if x < 0 or y < 0:
        raise PlanError(f"{trail}: box origin must be >= 0")
    return (x, y, w, h)


def boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def sample_background(image: Image.Image, box: tuple[int, int, int, int], ring: int = 3) -> tuple[int, int, int]:
    """Median color of a ring around the box, clipped to the image."""
    width, height = image.size
    x, y, w, h = box
    x0, y0 = max(0, x - ring), max(0, y - ring)
    x1, y1 = min(width, x + w + ring), min(height, y + h + ring)
    pixels: list[tuple[int, int, int]] = []
    rgb = image.convert("RGB")
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            inside = x <= xx < x + w and y <= yy < y + h
            if not inside:
                pixels.append(rgb.getpixel((xx, yy)))
    if not pixels:
        # Degenerate box covering (almost) the whole image: fall back to the
        # box's own border row median.
        for xx in range(x, min(x + w, width)):
            pixels.append(rgb.getpixel((xx, y)))
            pixels.append(rgb.getpixel((xx, min(y + h - 1, height - 1))))
    if not pixels:
        raise PlanError("cannot sample background: empty sampling region")
    pixels.sort()
    rs = sorted(p[0] for p in pixels)
    gs = sorted(p[1] for p in pixels)
    bs = sorted(p[2] for p in pixels)
    mid = len(pixels) // 2
    return (rs[mid], gs[mid], bs[mid])


def estimate_text_color(image: Image.Image, box: tuple[int, int, int, int], background: tuple[int, int, int]) -> tuple[int, int, int]:
    """Estimate the original glyph color: average of pixels whose distance
    from the background is in the top decile inside the box."""
    rgb = image.convert("RGB")
    x, y, w, h = box
    width, height = rgb.size
    x1, y1 = min(x + w, width), min(y + h, height)
    samples: list[tuple[int, int, int]] = []
    distances: list[tuple[float, tuple[int, int, int]]] = []
    for yy in range(y, y1):
        for xx in range(x, x1):
            px = rgb.getpixel((xx, yy))
            dist = sum((px[i] - background[i]) ** 2 for i in range(3)) ** 0.5
            distances.append((dist, px))
    distances.sort(key=lambda item: item[0], reverse=True)
    top = distances[: max(1, len(distances) // 10)]
    strong = [px for dist, px in top if dist >= 40]
    samples = strong or [px for _, px in top]
    if not samples:
        return (0, 0, 0)
    r = sum(p[0] for p in samples) // len(samples)
    g = sum(p[1] for p in samples) // len(samples)
    b = sum(p[2] for p in samples) // len(samples)
    return (r, g, b)


def find_font(family: str | None, need_cjk: bool) -> str | None:
    """Locate a usable TTF/TTC. Order: fc-match by family, common CJK paths."""
    if family:
        try:
            out = subprocess.run(
                ["fc-match", "-f", "%{file}", family],
                capture_output=True, text=True, timeout=15, check=False,
            )
            candidate = out.stdout.strip()
            if out.returncode == 0 and candidate and Path(candidate).is_file():
                return candidate
        except (OSError, subprocess.SubprocessError):
            pass
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    ]
    if need_cjk:
        try:
            out = subprocess.run(
                ["fc-list", ":lang=zh", "file"], capture_output=True, text=True,
                timeout=15, check=False,
            )
            if out.returncode == 0:
                for line in out.stdout.splitlines():
                    path = line.strip().rstrip(":")
                    if path and Path(path).is_file():
                        return path
        except (OSError, subprocess.SubprocessError):
            pass
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    return None


def text_has_cjk(text: str) -> bool:
    return any("一" <= ch <= "鿿" or "豈" <= ch <= "﫿" for ch in text)


def measure(draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, lines: list[str], spacing: int) -> tuple[int, int]:
    max_w = 0
    total_h = 0
    for index, line in enumerate(lines):
        box = draw.textbbox((0, 0), line, font=font)
        max_w = max(max_w, box[2] - box[0])
        line_h = box[3] - box[1]
        total_h += line_h + (spacing if index else 0)
    return max_w, total_h


def draw_label(
    draw: ImageDraw.ImageDraw,
    font_file: str,
    lines: list[str],
    box: tuple[int, int, int, int],
    align: str,
    color: tuple[int, int, int],
    size_px: int,
    min_size_px: int,
    line_spacing_ratio: float,
    padding: int,
    grow_px: int,
) -> dict[str, Any]:
    """Fit and draw the lines inside box, shrinking then growing if allowed."""
    x, y, w, h = box
    size = max(1, size_px)
    fitted = False
    used_box = box
    while size >= max(1, min_size_px):
        font = ImageFont.truetype(font_file, size)
        spacing = max(1, int(round(size * (line_spacing_ratio - 1.0)))) if line_spacing_ratio > 1.0 else max(1, size // 4)
        text_w, text_h = measure(draw, font, lines, spacing)
        if text_w <= w - 2 * padding and text_h <= h - 2 * padding:
            fitted = True
            break
        size -= 1
    if not fitted and grow_px > 0:
        x2, y2 = max(0, x - grow_px), max(0, y - grow_px)
        w2, h2 = w + 2 * grow_px, h + 2 * grow_px
        size = max(1, size_px)
        while size >= max(1, min_size_px):
            font = ImageFont.truetype(font_file, size)
            spacing = max(1, int(round(size * (line_spacing_ratio - 1.0)))) if line_spacing_ratio > 1.0 else max(1, size // 4)
            text_w, text_h = measure(draw, font, lines, spacing)
            if text_w <= w2 - 2 * padding and text_h <= h2 - 2 * padding:
                fitted = True
                used_box = (x2, y2, w2, h2)
                break
            size -= 1
    if not fitted:
        font = ImageFont.truetype(font_file, max(1, min_size_px))
        spacing = max(1, min_size_px // 4)
        text_w, text_h = measure(draw, font, lines, spacing)
        size = max(1, min_size_px)
    bx, by, bw, bh = used_box
    if align == "left":
        tx = bx + padding
        anchor_x = "l"
    elif align == "right":
        tx = bx + bw - padding
        anchor_x = "r"
    else:
        tx = bx + bw // 2
        anchor_x = "m"
    ty = by + bh // 2
    draw.multiline_text(
        (tx, ty), "\n".join(lines), font=font, fill=color,
        anchor=anchor_x + "m", align=align if align in {"left", "right", "center"} else "center",
        spacing=spacing,
    )
    return {
        "size_px": size, "requested_size_px": size_px, "fits_box": fitted,
        "draw_box": list(used_box), "text_width": text_w, "text_height": text_h,
    }


def normalize_plan(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise PlanError("plan root must be a JSON object")
    mode = raw.get("language_mode")
    if mode not in VALID_MODES:
        raise PlanError(f"language_mode must be one of {sorted(VALID_MODES)}")
    labels_raw = raw.get("labels")
    if not isinstance(labels_raw, list) or not labels_raw:
        raise PlanError("labels must be a non-empty array")
    base_font = raw.get("font", {})
    if not isinstance(base_font, dict):
        raise PlanError("font must be an object when present")
    labels = []
    seen_ids: set[str] = set()
    for index, item in enumerate(labels_raw):
        trail = f"labels[{index}]"
        if not isinstance(item, dict):
            raise PlanError(f"{trail}: must be an object")
        label_id = str(item.get("id") or f"label-{index + 1}")
        if label_id in seen_ids:
            raise PlanError(f"{trail}: duplicate id {label_id!r}")
        seen_ids.add(label_id)
        action = item.get("action", "replace")
        if action not in VALID_ACTIONS:
            raise PlanError(f"{trail}: action must be one of {sorted(VALID_ACTIONS)}")
        box = require_box(item.get("box"), f"{trail}.box")
        lines = item.get("lines", [])
        if action == "replace":
            if not isinstance(lines, list) or not lines or not all(isinstance(v, str) and v for v in lines):
                raise PlanError(f"{trail}.lines: replace requires a non-empty array of nonempty strings")
            if mode == "bilingual" and len(lines) != 2 and not item.get("separator"):
                raise PlanError(f"{trail}: bilingual labels need exactly two supplied lines")
            if item.get("separator") is not None and (mode != "bilingual" or len(lines) != 2):
                raise PlanError(f"{trail}.separator: valid only in bilingual mode with exactly two lines")
        else:
            if lines:
                raise PlanError(f"{trail}.lines: delete labels must not define lines")
        labels.append({
            "id": label_id, "action": action, "box": box,
            "expected_old": item.get("expected_old"),
            "lines": list(lines),
            "languages": item.get("languages", []),
            "separator": item.get("separator"),
            "align": item.get("align", "center"),
            "font": item.get("font", {}),
            "line_spacing": float(item.get("line_spacing", 1.25)),
            "padding": int(item.get("padding", 4)),
            "grow_px": int(item.get("grow_px", 0)),
            "background": item.get("background", {"mode": "sample"}),
            "color": item.get("color", "auto"),
        })
    for i, left in enumerate(labels):
        for right in labels[i + 1:]:
            if boxes_overlap(left["box"], right["box"]):
                raise PlanError(f"label boxes overlap: {left['id']!r} vs {right['id']!r}")
    return {
        "language_mode": mode,
        "case_id": raw.get("case_id"),
        "font": base_font,
        "labels": labels,
        "min_size_px": int(raw.get("min_size_px", base_font.get("min_size_px", 10))),
        "default_size_px": int(base_font.get("size_px", 24)),
        "font_file": base_font.get("file"),
        "font_family": base_font.get("family"),
        "synthetic": bool(raw.get("synthetic", False)),
    }


def run_edit(args: argparse.Namespace) -> int:
    plan = normalize_plan(load_json(args.plan))
    source = args.source.resolve()
    output = args.output.resolve()
    if source == output:
        raise PlanError("output must not overwrite the source image")
    image = Image.open(source)
    image.load()
    if image.format != "PNG":
        raise PlanError(f"source must be PNG, got {image.format!r}")
    canvas = image.convert("RGB")
    work = canvas.copy()
    draw = ImageDraw.Draw(work)
    width, height = work.size
    all_lines = [line for label in plan["labels"] for line in label["lines"]]
    need_cjk = any(text_has_cjk(line) for line in all_lines)
    font_file = args.font_file or plan["font_file"] or find_font(plan["font_family"], need_cjk)
    limitations: list[str] = []
    if font_file is None:
        limitations.append(
            "no TrueType font found; labels cannot be drawn — discover one with "
            "`fc-list` and pass --font-file, or set font.file in the plan")
    records = []
    for label in plan["labels"]:
        x, y, w, h = label["box"]
        if x + w > width or y + h > height:
            raise PlanError(f"label {label['id']!r}: box exceeds canvas {width}x{height}")
        background = label["background"]
        bg_mode = background.get("mode", "sample") if isinstance(background, dict) else "sample"
        bg_color: tuple[int, int, int] | None
        if bg_mode == "sample":
            bg_color = sample_background(work, label["box"])
        elif bg_mode == "solid":
            bg_color = parse_color(background.get("color"), f"label {label['id']!r}.background.color")
        elif bg_mode == "none":
            bg_color = None
        else:
            raise PlanError(f"label {label['id']!r}: background.mode must be sample|solid|none")
        if bg_color is not None:
            draw.rectangle([x, y, x + w, y + h], fill=bg_color)
        record: dict[str, Any] = {
            "id": label["id"], "action": label["action"],
            "expected_old": label["expected_old"],
            "lines": label["lines"], "languages": label["languages"],
            "box": list(label["box"]),
            "background": {"mode": bg_mode, "color": color_hex(bg_color) if bg_color else None},
        }
        if label["action"] == "replace":
            lines = list(label["lines"])
            if label.get("separator"):
                lines = [label["separator"].join(lines)]
            color_value = label["color"]
            if color_value == "auto":
                color = estimate_text_color(canvas, label["box"], bg_color or (255, 255, 255))
            else:
                color = parse_color(color_value, f"label {label['id']!r}.color")
            label_font = label["font"] if isinstance(label["font"], dict) else {}
            this_font_file = label_font.get("file") or font_file
            if not this_font_file or not Path(this_font_file).is_file():
                raise PlanError(f"label {label['id']!r}: no usable font file; pass --font-file or font.file")
            size_px = int(label_font.get("size_px", plan["default_size_px"]))
            min_size = int(label_font.get("min_size_px", plan["min_size_px"]))
            fit = draw_label(
                draw, this_font_file, lines, label["box"], label["align"], color,
                size_px, min_size, label["line_spacing"], label["padding"], label["grow_px"],
            )
            record.update({
                "rendered_lines": lines,
                "font": {"file": this_font_file, "family": plan["font_family"]},
                "color": color_hex(color),
                **fit,
            })
            if not fit["fits_box"]:
                limitations.append(
                    f"label {label['id']!r}: text drawn at min size {fit['size_px']}px still exceeds box; inspect visually")
            record["status"] = "edited"
        else:
            record["status"] = "deleted"
        records.append(record)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    work.save(args.output, format="PNG")

    # --- independent checks against the source ---
    produced = Image.open(args.output)
    produced.load()
    produced_rgb = produced.convert("RGB")
    if produced_rgb.size != canvas.size:
        raise PlanError("output canvas size changed; refusing result")
    src_bytes = canvas.tobytes()
    out_bytes = produced_rgb.tobytes()
    mask = bytearray(width * height)
    for label in plan["labels"]:
        x, y, w, h = label["box"]
        grow = label["grow_px"] if label["action"] == "replace" else 0
        x0, y0 = max(0, x - grow), max(0, y - grow)
        x1, y1 = min(width, x + w + grow), min(height, y + h + grow)
        for yy in range(y0, y1):
            base = yy * width
            for xx in range(x0, x1):
                mask[base + xx] = 1
    max_diff = 0
    channels = 3
    for offset in range(0, len(src_bytes), channels):
        if mask[offset // channels]:
            continue
        diff = max(abs(src_bytes[offset + c] - out_bytes[offset + c]) for c in range(channels))
        if diff > max_diff:
            max_diff = diff
    preservation_passed = max_diff == 0
    check = {
        "schema_version": CHECK_SCHEMA,
        "case_id": plan["case_id"],
        "figure": args.output.name,
        "figure_sha256": sha256_file(args.output),
        "figure_bytes": args.output.stat().st_size,
        "canvas": {"width": width, "height": height, "same_as_source": True},
        "language_mode": plan["language_mode"],
        "labels": records,
        "preservation": {
            "method": "byte-level RGB diff of every pixel outside the authorized label boxes",
            "label_boxes": len(plan["labels"]),
            "max_abs_diff_outside_boxes": max_diff,
            "passed": preservation_passed,
        },
        "layout": {
            "label_boxes_mutually_non_overlapping": True,
            "all_labels_fit_box": all(r.get("fits_box", True) for r in records),
        },
        "text_accuracy": {
            "method": "deterministic Pillow draw of the exact supplied Unicode strings; "
                      "old text was covered, not OCR-verified",
            "agent_visual_readback": "pending",
            "note": "agent must open the output figure, compare every rendered label "
                    "against the supplied strings, then run with --confirm-visual",
        },
        "synthetic": plan["synthetic"],
        "limitations": limitations,
        "passed": preservation_passed and not limitations,
    }
    args.check.parent.mkdir(parents=True, exist_ok=True)
    with args.check.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(check, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({
        "output": str(args.output), "check": str(args.check),
        "preservation_passed": preservation_passed, "limitations": limitations,
    }, ensure_ascii=False))
    return 0 if preservation_passed else 1


def run_confirm(args: argparse.Namespace) -> int:
    check = load_json(args.check)
    if not isinstance(check, dict) or check.get("schema_version") != CHECK_SCHEMA:
        raise PlanError("not a labels_check.json produced by this tool")
    check["text_accuracy"]["agent_visual_readback"] = "passed"
    check["passed"] = bool(check["preservation"]["passed"]) and not check.get("limitations")
    with args.check.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(check, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"PASS: visual readback confirmed in {args.check}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, help="label plan JSON")
    parser.add_argument("--source", type=Path, help="source original.png")
    parser.add_argument("--output", type=Path, help="output figure.png")
    parser.add_argument("--check", type=Path, help="labels_check.json path (edit or confirm)")
    parser.add_argument("--font-file", type=str, default=None, help="explicit TTF/TTC override")
    parser.add_argument("--confirm-visual", action="store_true",
                        help="record that the agent visually verified the output figure")
    args = parser.parse_args()
    if args.confirm_visual:
        if not args.check:
            print("ERROR: --confirm-visual needs --check", file=sys.stderr)
            return 2
        return run_confirm(args)
    for name in ("plan", "source", "output", "check"):
        if getattr(args, name) is None:
            print(f"ERROR: --{name.replace('_', '-')} is required", file=sys.stderr)
            return 2
    return run_edit(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PlanError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
