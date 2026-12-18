from pydantic import BaseModel

from . import ProviderModelEntry


class PatchProviderRequest(BaseModel):
    """Key-by-key merge for PATCH /providers/{id}: a null env_vars value deletes that key.

    Violation prevented: Leaky Narrative — PUT's read-modify-write moved every stored value through the client.
    """
    base_url: str | None = None
    env_vars: dict[str, str | None] | None = None
    display_name: str | None = None
    available_models: list[ProviderModelEntry] | None = None
    is_active: bool | None = None
    is_default: bool | None = None
