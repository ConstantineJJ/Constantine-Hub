__all__ = []

__version__ = "0.2.0"

# Capabilities an installed adapter must expose. verify_install.py and the ConHub
# updater reject a delivered copy that lacks any of them (for example a rebuilt
# release that restored the old fixed three-skill adapter).
FEATURES = ("manifest-catalog", "central-context", "headless-safe-addon")
