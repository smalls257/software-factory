"""Secret-name declarations carried by registry rows; values never live here."""
from pydantic import BaseModel


class SecretReq(BaseModel):
    """Legacy catalog_nodes.required_secrets JSONB schema compatibility."""
    name: str
    scope_kind: str = "global"
    required: bool = True
    description: str = ""


class SecretRefBinding(BaseModel):
    """Which env key of a provider reads which worker secret (derived from its `secret://` values)."""
    env_key: str
    name: str
