from __future__ import annotations

import multiprocessing

from shea.gui.desktop import start_desktop_app


def main() -> None:
    multiprocessing.freeze_support()
    start_desktop_app()


if __name__ == "__main__":
    main()