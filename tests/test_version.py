"""
Package metadata tests.
"""
import importlib.metadata

import use_event


def test_version_matches_package_metadata():
    """The package version should come from installed distribution metadata."""
    assert use_event.__version__ == importlib.metadata.version("use-event")
