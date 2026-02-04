#!/usr/bin/env python3
"""Setup script for GuatX-Code (for legacy pip install -e .)"""

from setuptools import setup, find_packages

setup(
    name="guatx-code",
    version="1.0.0",
    packages=find_packages(include=["backend*", "cli*"]),
    entry_points={
        "console_scripts": [
            "guatx-code=cli.main:main",
            "guatx-code-server=backend.main:main",
        ],
    },
)
