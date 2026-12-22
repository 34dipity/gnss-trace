import os
import sys
import unittest
from tempfile import TemporaryDirectory


def run(pattern: str = "test*.py") -> bool:
    with TemporaryDirectory() as home:
        os.environ.update(
            HOME=home,
            XDG_CONFIG_HOME=f"{home}/config",
            XDG_DATA_HOME=f"{home}/data",
            XDG_CACHE_HOME=f"{home}/cache",
            GIO_MODULE_DIR=f"{home}/modules",
            GIO_EXTRA_MODULES="",
            GIO_USE_VFS="local",
            GIO_USE_VOLUME_MONITOR="unix",
            GSETTINGS_BACKEND="memory",
            GTK_IM_MODULE="gtk-im-context-simple",
            GTK_USE_PORTAL="0",
            G_DEBUG="fatal-warnings",
            NO_AT_BRIDGE="1",
        )
        suite = unittest.defaultTestLoader.discover("tests", pattern=pattern)
        result = unittest.TextTestRunner().run(suite)
        return result.testsRun > 0 and result.wasSuccessful()


if __name__ == "__main__":
    sys.exit(0 if run(*sys.argv[1:]) else 1)
