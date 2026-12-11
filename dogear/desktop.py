"""Launch desktop applications at a folder in the local workspace."""

from pathlib import Path
from shutil import which
import subprocess


def workspace_folder(root, path):
    folder = Path(path).resolve()
    if not folder.is_relative_to(Path(root).resolve()) or not folder.is_dir():
        raise ValueError("This folder is no longer available in your Dogear workspace.")
    return folder


def open_location(root, path, *, terminal=False):
    folder = workspace_folder(root, path)
    if terminal:
        kitty = which("kitty")
        if not kitty:
            raise ValueError("Install Kitty to open this folder in a terminal.")
        command = [kitty, "--directory", str(folder)]
    else:
        command = [which("nautilus") or "xdg-open", folder.as_uri()]
    subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
