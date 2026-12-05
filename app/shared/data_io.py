import json
import os
from pathlib import Path
from shutil import copy2, rmtree
from uuid import uuid4

import pandas as pd

from app.shared.recording_metadata import validate_recording_metadata


def write_recording(
    file_path: str | Path, data: pd.DataFrame, metadata: dict
) -> str | None:
    """Stage a CSV and its sidecar, and recover the originals if publication fails."""
    destination = Path(file_path)
    sidecar = destination.with_suffix(".json")
    if destination == sidecar:
        return "The recording CSV and its JSON metadata require different filenames."

    staging = destination.parent / f".recording-{uuid4().hex}"
    try:
        # Windows moves retain the staged files' ACLs. Use normal inheritance there
        # so publishing a recording gives it the same access as a direct save.
        staging.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    except OSError as exc:
        return f"Could not prepare the CSV and JSON destination. {exc}"

    preserve_staging = False
    try:
        staged_csv = staging / "recording.csv"
        staged_json = staging / "recording.json"
        if error := write_data(staged_csv, data):
            return f"Could not write the recording CSV. {error}"
        if error := write_metadata(staged_json, metadata):
            return f"Could not write the recording metadata JSON. {error}"

        # Publish the sidecar first so only the smaller file needs a rollback copy.
        backup = staging / "previous.json"
        if sidecar.exists():
            copy2(sidecar, backup)
        staged_json.replace(sidecar)

        try:
            staged_csv.replace(destination)
        except OSError as exc:
            try:
                if backup.exists():
                    backup.replace(sidecar)
                else:
                    sidecar.unlink()
            except OSError as rollback_error:
                preserve_staging = True
                return (
                    f"Could not publish the recording CSV. {exc}. "
                    f"Metadata recovery failed ({rollback_error}). "
                    f"Recovery files are in {staging}."
                )
            return f"Could not publish the recording CSV. {exc}"
    except OSError as exc:
        return f"Could not publish the recording metadata JSON. {exc}"
    finally:
        if not preserve_staging:
            rmtree(staging, ignore_errors=True)

    return None


def write_data(file_path, df) -> None | str:
    """Write experiment data to a CSV file.

    Args:
        file_path (str): The path to the CSV file to write.
        df (pd.DataFrame): The DataFrame to write to the CSV file.

    Returns:
        None | str: None if successful, or an error message if an error occurs.
    """
    try:
        df.to_csv(file_path, index=False, float_format="%.9g")
    except (OSError, TypeError, ValueError) as e:
        return str(e)


def read_data(file_path) -> pd.DataFrame | str:
    """Read experiment data in CSV format from file path.

    Args:
        file_path (str): The path to the CSV file to read.

    Returns:
        pd.DataFrame | str: The DataFrame read from the CSV file, or an error message if an error occurs.
    """
    try:
        return pd.read_csv(file_path)
    except (OSError, TypeError, ValueError) as e:
        return str(e)


def write_metadata(file_path, metadata) -> None | str:
    """Write experiment metadata to a JSON file.

    Args:
        file_path (str): The path to the JSON file to write.
        metadata (dict): The metadata dictionary to write to the JSON file.

    Returns:
        None | str: None if successful, or an error message if an error occurs.
    """
    try:
        with open(file_path, "w") as f:
            json.dump(metadata, f, indent=4)
    except (OSError, TypeError, ValueError, RecursionError) as e:
        return str(e)


def read_metadata(file_path) -> dict | str:
    """Read a JSON object or return a description of the failure."""
    try:
        with open(file_path) as f:
            state = json.load(f)
    except (OSError, TypeError, ValueError, RecursionError) as e:
        return str(e)

    return state if isinstance(state, dict) else "Expected a JSON object."


def read_recording_metadata(
    file_path, *, row_count: int | None = None
) -> tuple[dict, dict] | str:
    """Read the existing recording JSON wrapper into metadata and saved settings."""
    state = read_metadata(file_path)
    if isinstance(state, str):
        return state
    if (
        "metadata" not in state
        or any(
            not isinstance(state.get(key, {}), dict)
            for key in ("metadata", "experiment_config", "stim_config")
        )
    ):
        return "Invalid recording format."
    metadata = state["metadata"]
    try:
        validate_recording_metadata(metadata, row_count)
    except ValueError as exc:
        return str(exc)

    config = dict(state.get("experiment_config", {}))
    if "stim_config" in state:
        config["stim_config"] = state["stim_config"]
    return metadata, config
