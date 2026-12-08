"""Application settings from an INI file.

The file has one [app] section. Values are strings.
"""
import configparser
import os


class Settings:
    def __init__(self, path, environ=None):
        self._cp = configparser.ConfigParser()
        self._cp.read(path)
        self._env = os.environ if environ is None else environ

    def get(self, name, default=None):
        key = "APP_" + name.upper()
        if key in self._env:
            return self._env[key]
        return self._cp.get("app", name, fallback=default)

    def get_int(self, name, default=None):
        value = self.get(name)
        if value is None:
            return default
        try:
            return int(value)
        except ValueError:
            raise ValueError("setting %s is not an integer: %r" % (name, value))
