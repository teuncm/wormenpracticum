"""Read and write self-contained recordings, raw exports and JSON presets."""

import json
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOWrapper
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, LargeZipFile, ZipFile

import numpy as np
import pandas as pd

from app.shared.recording_schema import RecordingDocument


@contextmanager
def _staged_file(destination: Path) -> Iterator[Path]:
    """Publish only a complete file, on the same volume as the destination."""
    staged = destination.with_name(f".{uuid4().hex}.tmp")
    try:
        yield staged
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def _write_csv_table(stream, data: pd.DataFrame) -> None:
    """Preserve the same numeric precision in archives and standalone tables.

    Small chunks let the GUI thread take the GIL between them while saving runs
    in the background. The output is identical.
    """
    data.to_csv(stream, index=False, float_format="%.17g", chunksize=1000)


def _validate_samples(data: pd.DataFrame, document: RecordingDocument) -> None:
    """Check that the settings describe the samples before saving or restoring."""
    document.recording.validate_frame(data)
    times = data["t_(s)"].to_numpy(dtype=float)
    intervals = np.diff(times)
    if not np.isfinite(times).all() or np.any(intervals <= 0):
        raise ValueError("Recording timestamps must be finite and increasing.")

    # Older captures round the timestamp column to fewer significant digits.
    rate = document.recording.sample_rate_hz
    if rate is not None and not np.allclose(intervals, 1 / rate, rtol=1e-3, atol=0):
        raise ValueError("Recording timestamps do not match the sample rate.")


def write_recording(
    file_path: str | Path, raw: pd.DataFrame, document: RecordingDocument
) -> str | None:
    """Stream the raw recording into a ZIP so large CSVs need no temporary copy."""
    destination = Path(file_path)
    if destination.suffix.lower() != ".worm":
        return "Choose a filename ending in .worm."

    try:
        _validate_samples(raw, document)
        metadata = json.dumps(document.to_dict(), indent=4, allow_nan=False)
        with (
            _staged_file(destination) as staged,
            # Level 1 compresses about 3x faster than 3 and the file is only ~4% larger.
            ZipFile(staged, "x", compression=ZIP_DEFLATED, compresslevel=1) as archive,
        ):
            archive.writestr(document.file.metadata_file, metadata)
            with (
                archive.open(document.file.data_file, "w", force_zip64=True) as member,
                TextIOWrapper(member, encoding="utf-8", newline="") as stream,
            ):
                _write_csv_table(stream, raw)
    except (
        OSError,
        TypeError,
        ValueError,
        OverflowError,
        RuntimeError,
        LargeZipFile,
        zlib.error,
    ) as error:
        return str(error)
    return None


def _read_document(archive: ZipFile) -> RecordingDocument:
    """Check member names against the manifest, independent of the outer filename."""
    names = archive.namelist()
    members = {Path(name).suffix: name for name in names}
    if (
        len(names) != 2
        or members.keys() != {".csv", ".json"}
        or any("/" in name or "\\" in name for name in names)
    ):
        raise ValueError("Expected one CSV and one JSON file in the recording.")

    payload = json.loads(archive.read(members[".json"]))
    if not isinstance(payload, dict):
        raise TypeError("Expected a JSON object for the recording settings.")
    document = RecordingDocument.from_dict(payload)
    if (
        document.file.data_file != members[".csv"]
        or document.file.metadata_file != members[".json"]
    ):
        raise ValueError("The recording settings refer to different files.")
    return document


def read_recording(
    file_path: str | Path,
) -> tuple[pd.DataFrame, RecordingDocument] | str:
    """Read both members directly, without extracting paths from an archive."""
    path = Path(file_path)
    if path.suffix.lower() != ".worm":
        return "Open a .worm recording. CSV files are for export only."

    try:
        with ZipFile(path) as archive:
            document = _read_document(archive)
            with archive.open(document.file.data_file) as member:
                raw = pd.read_csv(member, dtype=float)

        _validate_samples(raw, document)
        return raw, document
    except (BadZipFile, EOFError, zlib.error):
        return "The .worm file is damaged or is not a valid recording archive."
    except (OSError, RuntimeError) as error:
        return str(error)
    except (TypeError, ValueError, KeyError, OverflowError, IndexError) as error:
        return f"Invalid recording data or settings. {error}"


def export_csv(file_path: str | Path, data: pd.DataFrame) -> str | None:
    """Export a CSV copy while preserving the original data."""
    destination = Path(file_path)
    if destination.suffix.lower() != ".csv":
        return "Choose a filename ending in .csv."

    try:
        with (
            _staged_file(destination) as staged,
            staged.open("x", encoding="utf-8", newline="") as stream,
        ):
            _write_csv_table(stream, data)
    except (OSError, TypeError, ValueError) as error:
        return str(error)
    return None


def write_metadata(file_path, metadata) -> None | str:
    """Write a versioned design or protocol preset."""
    try:
        encoded = json.dumps(metadata, indent=4, allow_nan=False)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(encoded)
    except (OSError, TypeError, ValueError, RecursionError) as e:
        return str(e)


def read_metadata(file_path) -> dict | str:
    """Read a JSON object or return a description of the failure."""
    try:
        with open(file_path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, TypeError, ValueError, RecursionError) as e:
        return str(e)

    return state if isinstance(state, dict) else "Expected a JSON object."
