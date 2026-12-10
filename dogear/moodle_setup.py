"""Install the pinned, self-contained upstream Moodle connector for this user."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


VERSION = "1.2.1"
RELEASE = f"https://github.com/college-things/moodle-mcp/releases/download/v{VERSION}/moodle-mcp-{VERSION}.mcpb"
SHA256 = "3df04eecf13ebf95551c22d26771d7a7480a68e1ae37c4634b0cbb6e27937a34"


def install_dir():
    share = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return share / "dogear" / f"moodle-mcp-{VERSION}"


def executable():
    override = os.environ.get("DOGEAR_MOODLE_MCP")
    if override:
        return override
    managed = install_dir() / "dist/index.js"
    if managed.is_file():
        return str(managed)
    existing = shutil.which("moodle-mcp")
    if not existing:
        raise ValueError("Install the connector first with 'moodle setup'.")
    return existing


def install_bundle(blob, target):
    if hashlib.sha256(blob).hexdigest() != SHA256:
        raise ValueError("The Moodle connector download did not match its published checksum.")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as stage:
        archive = Path(stage) / "release.mcpb"
        archive.write_bytes(blob)
        package = Path(stage) / "package"
        with ZipFile(archive) as bundle:
            bundle.extractall(package)
            for member in bundle.infolist():
                if member.external_attr >> 16 & 0o111 and not member.is_dir():
                    (package / member.filename).chmod(0o755)
        (package / "dist/index.js").chmod(0o755)
        try:
            package.rename(target)
        except OSError:
            if not (target / "dist/index.js").is_file():
                raise


def setup():
    if not shutil.which("node"):
        raise ValueError("The Moodle connector requires Node.js 22 or later.")
    node = subprocess.run(["node", "--version"], capture_output=True, text=True, check=True)
    if int(node.stdout.strip().lstrip("v").split(".")[0]) < 22:
        raise ValueError("The Moodle connector requires Node.js 22 or later.")
    if not os.environ.get("DOGEAR_MOODLE_MCP") and not (install_dir() / "dist/index.js").is_file():
        print(f"Installing the Moodle connector v{VERSION} for your user account…", flush=True)
        with urlopen(RELEASE, timeout=90) as download:
            install_bundle(download.read(16 * 1024 * 1024), install_dir())
    print("Preparing Chromium for Moodle sign-in…", flush=True)
    env = {**os.environ, "PLAYWRIGHT_SKIP_BROWSER_GC": "1"}
    if subprocess.run([executable(), "browser-install"], env=env).returncode:
        raise ValueError("Chromium setup failed. Re-run 'moodle setup' to retry.")
