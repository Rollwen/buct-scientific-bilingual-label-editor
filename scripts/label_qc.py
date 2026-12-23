#!/usr/bin/env python3
"""Verify exact SVG target labels and byte-preserved non-target markup.

Uses the runtime edit plan and source/output SVGs. Optional PNG IHDR and declared
layout-box checks are supported. This does not replace rendered visual inspection
or OCR of raster outputs. Standard library only.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TEXT_ELEMENT = re.compile(r"<text(?=\s|>)[^>]*>.*?</text\s*>", re.DOTALL)
OPEN_TEXT = re.compile(r"^<text(?=\s|>)[^>]*>", re.DOTALL)
ID_ATTRIBUTE = re.compile(r"\sid\s*=\s*([\"'])(.*?)\1", re.DOTALL)
TSPAN = re.compile(r"<tspan(?=\s|>)[^>]*>.*?</tspan\s*>", re.DOTALL)


def read_text(path: Path) -> str:
    # Preserve and compare an optional UTF-8 BOM like every other source byte.
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def resolve(base: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else base / path


def element_id(fragment: str) -> str | None:
    opening = OPEN_TEXT.match(fragment)
    match = ID_ATTRIBUTE.search(opening.group(0)) if opening else None
    return match.group(2) if match else None


def strip_markup(value: str) -> str:
    value = re.sub(r"<!--.*?-->", "", value, flags=re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def text_lines(fragment: str) -> list[str]:
    opening = OPEN_TEXT.match(fragment)
    if not opening:
        return []
    inner = fragment[opening.end():fragment.rfind("</text")]
    spans = TSPAN.findall(inner)
    if spans:
        return [strip_markup(span[span.find(">") + 1:span.rfind("</tspan")]) for span in spans]
    return [strip_markup(inner)]


def text_map(source: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for match in TEXT_ELEMENT.finditer(source):
        identifier = element_id(match.group(0))
        if identifier:
            result.setdefault(identifier, []).append(match.group(0))
    return result


def mask_targets(source: str, targets: set[str]) -> str:
    return TEXT_ELEMENT.sub(
        lambda match: f"__TARGET_{element_id(match.group(0))}__"
        if element_id(match.group(0)) in targets else match.group(0), source)


def intersects(a: list[float], b: list[float]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return min(ax + aw, bx + bw) > max(ax, bx) and min(ay + ah, by + bh) > max(ay, by)


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("invalid PNG/IHDR")
    return struct.unpack(">II", header[16:24])


def valid_inline_separator(label: dict[str, Any]) -> bool:
    if "separator" not in label:
        return False
    separator = label["separator"]
    lines = label.get("lines")
    return (isinstance(separator, str) and "\n" not in separator and "\r" not in separator
            and isinstance(lines, list) and len(lines) == 2)


def expected_output_lines(label: dict[str, Any]) -> list[str] | None:
    lines = label.get("lines")
    if valid_inline_separator(label):
        return [label["separator"].join(lines)]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    base = args.plan.resolve().parent
    with args.plan.open("r", encoding="utf-8-sig") as handle:
        plan = json.load(handle)
    source = read_text(args.source)
    output = read_text(args.output)
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: Any) -> None:
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    try:
        ET.fromstring(output)
        check("output SVG well formed", True, str(args.output))
    except ET.ParseError as exc:
        check("output SVG well formed", False, str(exc))

    labels = plan.get("labels", [])
    targets = {label.get("id") for label in labels if isinstance(label, dict)}
    check("unique plan target IDs", None not in targets and len(targets) == len(labels),
          {"targets": sorted(str(item) for item in targets), "count": len(labels)})
    source_map = text_map(source)
    output_map = text_map(output)
    for label in labels:
        identifier = label.get("id")
        expected = label.get("lines")
        rendered_expected = expected_output_lines(label)
        if "separator" in label:
            check(f"{identifier}: valid bilingual inline separator", valid_inline_separator(label),
                  {"separator": label.get("separator"), "source_lines": expected})
        fragments = output_map.get(identifier, [])
        check(f"{identifier}: exactly one output target", len(fragments) == 1, len(fragments))
        check(f"{identifier}: exactly one source target", len(source_map.get(identifier, [])) == 1,
              len(source_map.get(identifier, [])))
        if len(fragments) == 1:
            actual = text_lines(fragments[0])
            check(f"{identifier}: exact label lines", actual == rendered_expected,
                  {"expected": rendered_expected, "actual": actual})
            old = label.get("expected_old")
            if old not in expected:
                check(f"{identifier}: superseded old text removed", old not in actual, actual)
        mode = label.get("language_mode", plan.get("language_mode"))
        if "separator" in label:
            check(f"{identifier}: separator requires bilingual mode", mode == "bilingual", mode)
        expected_count = {"bilingual": 1 if valid_inline_separator(label) else 2,
                          "zh": 1, "zh-cn": 1, "en": 1}.get(mode)
        if expected_count is not None:
            check(f"{identifier}: requested language line count", len(rendered_expected) == expected_count,
                  {"mode": mode, "expected_lines": expected_count, "actual_lines": len(rendered_expected)})
        if "languages" in label:
            check(f"{identifier}: declared language order", len(label["languages"]) == len(expected),
                  label["languages"])

    check("non-target markup unchanged", mask_targets(source, targets) == mask_targets(output, targets),
          "all bytes outside targeted <text> elements, including line endings")

    boxes = {entry["id"]: entry["bbox"] for entry in plan.get("layout_boxes", [])}
    protected = {entry["id"]: entry["bbox"] for entry in plan.get("protected_boxes", [])}
    for identifier, bbox in boxes.items():
        valid = (isinstance(bbox, list) and len(bbox) == 4
                 and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in bbox)
                 and bbox[2] > 0 and bbox[3] > 0)
        check(f"layout {identifier}: valid declared box", valid, bbox)
        if not valid:
            continue
        for other_id, other_box in boxes.items():
            if other_id > identifier:
                check(f"layout {identifier}/{other_id}: no declared overlap",
                      not intersects(bbox, other_box), "declared boxes only")
        for protected_id, protected_box in protected.items():
            check(f"layout {identifier}/{protected_id}: protected region clear",
                  not intersects(bbox, protected_box), "declared boxes only")

    output_png = plan.get("output_png")
    if plan.get("require_png") and not output_png:
        check("required PNG declared", False, "plan.output_png missing")
    if output_png:
        try:
            size = png_size(resolve(base, output_png))
            check("PNG exists and has valid IHDR", size[0] > 0 and size[1] > 0, size)
        except (OSError, ValueError) as exc:
            check("PNG exists and has valid IHDR", False, str(exc))

    report = {
        "schema_version": "1.0",
        "synthetic": bool(plan.get("synthetic", False)),
        "language_mode": plan.get("language_mode"),
        "pass": bool(checks) and all(item["pass"] for item in checks),
        "scope": "Exact SVG text and non-target markup; optional declared boxes/PNG header. Rendered inspection still required.",
        "checks": checks,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"{'PASS' if report['pass'] else 'FAIL'}: {args.report} ({len(checks)} checks)")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(2)
