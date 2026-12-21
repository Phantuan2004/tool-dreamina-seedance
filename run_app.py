"""PyInstaller entrypoint wrapper for Dreamina Controller."""

from dreamina_controller.app import main

if __name__ == "__main__":
    raise SystemExit(main())
