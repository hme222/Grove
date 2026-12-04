"""Whether this server is running as a deployed one. Production is APP_ENV=production, or any Render host (Render sets
RENDER=true itself), so a forgotten APP_ENV can't quietly turn the developer conveniences back on."""
import os


def is_production(env=os.environ) -> bool:
    if (env.get("APP_ENV") or "").strip().lower() == "production":
        return True
    return bool((env.get("RENDER") or "").strip())
