"""Keep secrets out of persisted run files, including reflected provider errors."""
import os
import re

_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[^\s\"'\\,;]+"),
    re.compile(r"(?i)(?<![\w-])sk-[a-z0-9_.-]{6,}"),
    re.compile(r"""(?i)["']?(?:x-api-key|api[_-]?key|aihubmix_api_key|authorization|access_token|password|secret)["']?\s*[:=]\s*["']?[^\s"'\\,;]+""")
)


def redact(text, env_name="AIHUBMIX_API_KEY"):
    for name in (env_name, "AIHUBMIX_API_KEY"):
        secret = os.environ.get(name, "").strip()
        if secret and len(secret) >= 5:
            text = text.replace(secret, "[REDACTED]")
    for pattern in _PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def clean(value, env_name="AIHUBMIX_API_KEY"):
    if isinstance(value, str):
        return redact(value, env_name)
    if isinstance(value, dict):
        private = {"api_key", "apikey", "x-api-key", "authorization", "password", "secret",
                   "access_token", "aihubmix_api_key"}
        return {redact(k, env_name): ("[REDACTED]" if k.casefold() in private else clean(v, env_name))
                for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [clean(v, env_name) for v in value]
    return value
