"""Select a model provider without changing the experiment pipeline."""

from src.aihubmix_client import AIHubMixClient
from src.ollama_client import OllamaClient


def create_model_client(config, record_call=None):
    provider = config.get("provider", "ollama").lower()
    if provider == "ollama":
        return OllamaClient(config, record_call)
    if provider == "aihubmix":
        return AIHubMixClient(config, record_call)
    raise ValueError(f"Unsupported model provider: {provider}")
