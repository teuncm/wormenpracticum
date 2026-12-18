"""Parse compact, one-based integer selections used by analysis views."""

import re
from collections.abc import Iterable

import numpy as np

from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT

_SELECTION_ITEM = re.compile(r"^(\d+)(?:\s*-\s*(\d+))?$")
_AI_CHANNEL = re.compile(r"ai(\d+)(?:_.*)?$", re.IGNORECASE)


def pin_number_from_column(column: str) -> int | None:
    """Convert a zero-based AI channel name to its one-based physical pin."""
    match = _AI_CHANNEL.fullmatch(column)
    return int(match.group(1)) + 1 if match else None


def display_pin_numbers(
    columns: Iterable[str], recorded_pins: dict[str, int]
) -> tuple[dict[str, int], set[int]]:
    """Use recorded pin numbers and assign unused display IDs to unlabeled columns."""
    # Explicit wiring takes precedence over any channel name that suggests the same pin.
    columns = tuple(columns)
    pins = {column: recorded_pins[column] for column in columns if column in recorded_pins}
    unlabeled = []
    for column in columns:
        if column in pins:
            continue
        pin = pin_number_from_column(column)
        if pin is None or pin in pins.values() or pin > LOGICAL_CHANNEL_COUNT:
            unlabeled.append(column)
        else:
            pins[column] = pin

    physical_pins = set(pins.values())
    next_pin = 1
    for column in unlabeled:
        while next_pin in physical_pins:
            next_pin += 1
        pins[column] = next_pin
        next_pin += 1

    return pins, physical_pins


def parse_display_selection(
    text: str, available: Iterable[int], *, strict: bool = True
) -> list[int]:
    """Return sorted selected IDs, validating against available IDs when strict.

    Ranges are intersected with the available IDs rather than expanded, so even
    a large range cannot allocate an unbounded list. In strict mode a range may
    end at the largest available ID and individual values must exist.
    """
    ids = sorted(set(available))
    if not text.strip():
        return ids

    available_set = set(ids)
    maximum = ids[-1] if ids else 0
    selected = set()
    for raw_item in text.split(","):
        item = raw_item.strip()
        match = _SELECTION_ITEM.fullmatch(item)
        if match is None:
            raise ValueError(f"Invalid selection item: {item or '(empty)'}")
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if first < 1 or last < 1:
            raise ValueError("Use positive integers only.")
        if last < first:
            raise ValueError(f"Range must ascend: {item}")
        if strict and last > maximum:
            raise ValueError(
                f"Selection ends at {last}; available IDs end at {maximum}."
            )
        if strict and match.group(2) is None and first not in available_set:
            raise ValueError(f"ID {first} is not available.")
        selected.update(value for value in ids if first <= value <= last)
    return sorted(selected)


def selected_stimulus_slices(
    sample_count: int, size: int, selected: Iterable[int]
) -> list[slice]:
    """Combine consecutive selected stimuli into one slice per visible run."""
    slices = []
    for number in selected:
        start = (number - 1) * size
        end = min(start + size, sample_count)
        if end <= start:
            continue
        if slices and slices[-1].stop == start:
            slices[-1] = slice(slices[-1].start, end)
        else:
            slices.append(slice(start, end))
    return slices


def slice_stimulus_trace(
    values: np.ndarray, slices: list[slice], *, repeat_last_at_gap: bool = False
) -> np.ndarray:
    """Reuse contiguous data and insert a separator between separate runs."""
    if not slices:
        return np.array([np.nan])
    if len(slices) == 1:
        return values[slices[0]]

    gap = np.array([np.nan])
    parts = [values[slices[0]]]
    for interval in slices[1:]:
        # Plot clipping searches timestamps in sorted order. Only voltage needs NaN.
        separator = parts[-1][-1:] if repeat_last_at_gap else gap
        parts.extend((separator, values[interval]))
    return np.concatenate(parts)


def focused_display_id(
    text: str, available: tuple[int, ...] | range, current: int | None
) -> int | None:
    """Keep the dropdown focus inside the selected range whenever possible."""
    if not available:
        return None
    if current not in available:
        current = available[0]
    if not text:
        return current

    selected = parse_display_selection(text, available, strict=False)
    return selected[0] if selected and current not in selected else current
