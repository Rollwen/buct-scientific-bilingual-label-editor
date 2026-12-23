#!/usr/bin/env python3
"""Edit only explicitly targeted SVG <text id=...> elements, without reserializing XML.

Input plan: {"labels":[{"id":"L1","expected_old":"old", "lines":["exact new"],
"font_size":16,"line_height":20,"x":10,"y":20,"text_anchor":"start",
"font_family":"Arial"}]}. All new strings come from the current case.
Standard library only; UTF-8 BOM and original line endings outside targets are kept.
Only literal whitespace-delimited id attributes identify targets; data-id never does.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TEXT_ELEMENT = re.compile(r"<text(?=\s|>)[^>]*>.*?</text\s*>", re.DOTALL)
OPEN_TEXT = re.compile(r"^<text(?=\s|>)[^>]*>", re.DOTALL)
ID_ATTRIBUTE = re.compile(r"\sid\s*=\s*([\"'])(.*?)\1", re.DOTALL)


def read_text_exact(path: Path) -> str:
    # Keep an optional UTF-8 BOM as an actual character so writing preserves it.
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def write_text_exact(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def element_id(fragment: str) -> str | None:
    opening = OPEN_TEXT.match(fragment)
    if not opening:
        return None
    match = ID_ATTRIBUTE.search(opening.group(0))
    return match.group(2) if match else None


def visible_text(fragment: str) -> str:
    opening = OPEN_TEXT.match(fragment)
    if not opening:
        return ""
    inner = fragment[opening.end():fragment.rfind("</text")]
    inner = re.sub(r"<!--.*?-->", "", inner, flags=re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()


def compact_visible_text(fragment: str) -> str:
    opening = OPEN_TEXT.match(fragment)
    if not opening:
        return ""
    inner = fragment[opening.end():fragment.rfind("</text")]
    inner = re.sub(r"<!--.*?-->", "", inner, flags=re.DOTALL)
    inner = re.sub(r">\s+<", "><", inner)
    return html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()


def format_number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"expected a finite number, got {value!r}")
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"expected a finite number, got {value!r}")
    return str(int(value)) if float(value).is_integer() else format(float(value), ".12g")


def set_attribute(opening: str, name: str, value: str) -> str:
    escaped = html.escape(value, quote=True)
    pattern = re.compile(rf"(\s{re.escape(name)}\s*=\s*)([\"'])(.*?)\2", re.DOTALL)
    replacement = lambda match: f'{match.group(1)}"{escaped}"'
    if pattern.search(opening):
        return pattern.sub(replacement, opening, count=1)
    return opening[:-1].rstrip() + f' {name}="{escaped}">'


def rendered_lines(label: dict[str, Any]) -> list[str]:
    if "separator" in label:
        return [label["separator"].join(label["lines"])]
    return label["lines"]


def replace_target(fragment: str, label: dict[str, Any]) -> tuple[str, str]:
    opening_match = OPEN_TEXT.match(fragment)
    if not opening_match:
        raise ValueError("target has no opening <text> tag")
    old = visible_text(fragment)
    compact_old = compact_visible_text(fragment)
    expected = label["expected_old"]
    if expected != old and expected != compact_old:
        raise ValueError(f"target {label['id']!r}: expected old text {expected!r}, got {old!r}")
    lines = label["lines"]
    if not isinstance(lines, list) or not lines or any(not isinstance(line, str) or line == "" for line in lines):
        raise ValueError(f"target {label['id']!r}: lines must be a nonempty list of nonempty strings")
    if any("\n" in line or "\r" in line for line in lines):
        raise ValueError(f"target {label['id']!r}: each line must be a separate lines item")
    if "separator" in label:
        separator = label["separator"]
        if not isinstance(separator, str) or "\n" in separator or "\r" in separator or len(lines) != 2:
            raise ValueError(f"target {label['id']!r}: separator requires exactly two source lines and no newline")

    opening = opening_match.group(0)
    for key, attribute in (("x", "x"), ("y", "y"), ("font_size", "font-size"),
                           ("text_anchor", "text-anchor"), ("font_family", "font-family")):
        if key in label:
            value = format_number(label[key]) if key in {"x", "y", "font_size"} else str(label[key])
            opening = set_attribute(opening, attribute, value)
    if "separator" in label:
        content = html.escape(rendered_lines(label)[0], quote=False)
    elif len(lines) == 1:
        content = html.escape(lines[0], quote=False)
    else:
        x_value = label.get("x")
        if x_value is None:
            x_match = re.search(r"\sx\s*=\s*([\"'])(.*?)\1", opening, re.DOTALL)
            if not x_match:
                raise ValueError(f"target {label['id']!r}: multiline layout requires an x coordinate")
            x_value = float(x_match.group(2))
        x = format_number(x_value)
        font_size = float(label.get("font_size", 16))
        line_height = format_number(label.get("line_height", font_size * 1.25))
        tspans = [f'<tspan x="{x}" dy="0">{html.escape(lines[0], quote=False)}</tspan>']
        tspans.extend(f'<tspan x="{x}" dy="{line_height}">{html.escape(line, quote=False)}</tspan>'
                      for line in lines[1:])
        content = "".join(tspans)
    return opening + content + "</text>", old


def mask_targets(text: str, target_ids: set[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        fragment = match.group(0)
        identifier = element_id(fragment)
        return f"__TARGET_{identifier}__" if identifier in target_ids else fragment
    return TEXT_ELEMENT.sub(replace, text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    args = parser.parse_args()
    if args.source.resolve() == args.output.resolve():
        raise ValueError("refusing to overwrite source SVG; choose a separate runtime output")
    with args.plan.open("r", encoding="utf-8-sig") as handle:
        plan = json.load(handle)
    labels = plan["labels"]
    if not isinstance(labels, list) or not labels:
        raise ValueError("plan.labels must be a nonempty list")
    target_ids = [label["id"] for label in labels]
    if len(set(target_ids)) != len(target_ids):
        raise ValueError("duplicate target IDs in plan")

    source = read_text_exact(args.source)
    matches = list(TEXT_ELEMENT.finditer(source))
    by_id: dict[str, list[re.Match[str]]] = {}
    for match in matches:
        identifier = element_id(match.group(0))
        if identifier:
            by_id.setdefault(identifier, []).append(match)
    for label in labels:
        if "separator" in label and label.get("language_mode", plan.get("language_mode")) != "bilingual":
            raise ValueError(f"target {label['id']!r}: separator is only valid in bilingual mode")
    for identifier in target_ids:
        if len(by_id.get(identifier, [])) != 1:
            raise ValueError(f"target {identifier!r}: expected exactly one <text> element")

    replacements: list[tuple[int, int, str, str, list[str]]] = []
    for label in labels:
        match = by_id[label["id"]][0]
        replacement, old = replace_target(match.group(0), label)
        replacements.append((match.start(), match.end(), replacement, old, label["lines"]))
    output = source
    for start, end, replacement, _, _ in sorted(replacements, reverse=True):
        output = output[:start] + replacement + output[end:]
    ET.fromstring(output)  # well-formedness check before replacing any destination
    unchanged = mask_targets(source, set(target_ids)) == mask_targets(output, set(target_ids))
    if not unchanged:
        raise AssertionError("internal safety check: non-target SVG markup changed")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".tmp")
    write_text_exact(temporary, output)
    os.replace(temporary, args.output)
    audit = {
        "schema_version": "1.0",
        "synthetic": bool(plan.get("synthetic", False)),
        "language_mode": plan.get("language_mode"),
        "source_svg": str(args.source),
        "output_svg": str(args.output),
        "source_sha256_utf8": digest(source),
        "output_sha256_utf8": digest(output),
        "non_target_markup_unchanged": unchanged,
        "labels": [],
        "visual_check": "required separately; this audit does not claim rendered overlap detection",
    }
    # Report labels in plan order, independently of their byte positions in the SVG.
    old_by_id = {label["id"]: visible_text(by_id[label["id"]][0].group(0)) for label in labels}
    audit["labels"] = []
    for label in labels:
        entry = {"id": label["id"], "old": old_by_id[label["id"]],
                 "lines": label["lines"], "rendered_lines": rendered_lines(label),
                 "exact_plan_text": True}
        if "separator" in label:
            entry["separator"] = label["separator"]
        audit["labels"].append(entry)
    args.audit.parent.mkdir(parents=True, exist_ok=True)
    with args.audit.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"PASS: edited {len(labels)} labels; non-target markup unchanged; wrote {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, ValueError, AssertionError, OSError, ET.ParseError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(2)
