"""Application settings from an INI file.

The file has one [app] section. Values are strings.
"""
import configparser


class Settings:
    def __init__(self, path):
        self._cp = configparser.ConfigParser()
        self._cp.read(path)

    def get(self, name, default=None):
        return self._cp.get("app", name, fallback=default)
