"""Convert JSON-style settings, as export_state returns them, for the typed model API."""

from app.app_model import AppModel
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.filter.filter_config import FilterConfig
from app.feature.stimulus.stimulus_config import StimulusConfig


def import_settings(model: AppModel, state: dict) -> None:
    """Decode each section, then stage them in one model update like a preset load."""
    model.import_state(
        design=StimulusConfig.from_dict(state["stim_config"]) if "stim_config" in state else None,
        protocol=ProtocolConfig(**state["protocol_config"]) if "protocol_config" in state else None,
        filters=FilterConfig(**state["filter_config"]) if "filter_config" in state else None,
    )
