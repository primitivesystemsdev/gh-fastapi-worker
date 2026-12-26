"""Run the same command as the GitHub extension in an isolated interpreter."""

import os
import sys


def main():
    script = os.path.join(os.path.dirname(__file__), "gh-fastapi-worker")
    os.execv(sys.executable, [sys.executable, "-ISB", script, *sys.argv[1:]])
