"""Helper package for the Hermes Horizon Sprint 1 immutable QA contract (prj-2612-04).

Modules
-------
``adb_utils``
    adb discovery ($ANDROID_HOME/platform-tools/adb -> PATH), a ``Device``
    wrapper that always addresses devices with ``-s <serial>``, uiautomator
    dump capture/parsing, screencap + mean-luminance (Pillow), the AUTH seam
    broadcast helper, and app launch / force-stop / install helpers.
``gateway_stub``
    Session-level probe/spawn/teardown of the local Mac gateway stub
    (FastAPI/Uvicorn ``horizon_gateway.main:app``, HTTPS 127.0.0.1:8643,
    self-signed dev cert), used by S01-T5.

These helpers carry NO test cases of their own. Every assertion lives in
``tests/contract/test_*.py``; ``tests/contract/conftest.py`` inserts the
``tests/`` directory onto ``sys.path`` so ``helpers`` imports work.
Nothing here ever boots an emulator, touches the public internet, or
mutates the real repo tree.
"""
