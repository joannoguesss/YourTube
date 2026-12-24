"""Command line entry point. Use the "yourtube" script instead of calling this directly."""

import argparse
import getpass
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from .auth import PasswordStore, is_local_address
from .main import create_app
from .youtube import YouTubeError, _load_video

DEFAULT_PORT = 8710
CONFIG_DIR = Path(os.environ.get("YOURTUBE_CONFIG_DIR") or Path(__file__).resolve().parent.parent / ".local")
CHECK_VIDEO = "aqz-KE-bpKQ"


def ask_password(store: PasswordStore) -> None:
    while True:
        password = getpass.getpass("New password for your local network: ")
        if password != getpass.getpass("Repeat it: "):
            print("The passwords are different. Try again.")
            continue
        try:
            store.save(password)
        except ValueError as error:
            print(error)
            continue
        print("Password saved.")
        return


def lan_address() -> str | None:
    """Find this computer's address. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return None
        address = probe.getsockname()[0]
    return address if is_local_address(address) else None


def port_is_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def open_browser_when_ready(url: str, port: int) -> None:
    for _ in range(100):
        if port_is_busy(port):
            webbrowser.open(url)
            return
        time.sleep(0.1)


def run(port: int, lan: bool, browser: bool) -> int:
    url = f"http://localhost:{port}"
    if port_is_busy(port):
        print(f"Port {port} is already in use. If YourTube is running, open {url}")
        return 1
    store = PasswordStore(CONFIG_DIR / "password.json")
    if lan and not store.exists():
        if not sys.stdin.isatty():
            print('Set a password first with "./yourtube password".')
            return 1
        ask_password(store)

    print(f"YourTube is running at {url}")
    if lan:
        address = lan_address()
        print(f"On your local network: http://{address}:{port}" if address else "No local network was found.")
    print("Press Ctrl+C to stop it.", flush=True)
    if browser:
        threading.Thread(target=open_browser_when_ready, args=(url, port), daemon=True).start()
    uvicorn.run(
        create_app(store if lan else None),
        host="0.0.0.0" if lan else "127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        proxy_headers=False,
        server_header=False,
        timeout_graceful_shutdown=3,
    )
    return 0


def check() -> int:
    try:
        video = _load_video(CHECK_VIDEO)
    except YouTubeError as error:
        print(f"YouTube check failed: {error}")
        return 1
    print(f"YouTube check passed ({len(video.videos)} qualities found).")
    return 0


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(prog="yourtube")
    parser.add_argument("command", nargs="?", default="start", choices=["start", "lan", "password", "check"])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args()
    if options.command == "password":
        ask_password(PasswordStore(CONFIG_DIR / "password.json"))
        return 0
    if options.command == "check":
        return check()
    return run(options.port, options.command == "lan", not options.no_browser)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
