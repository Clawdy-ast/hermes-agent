from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from types import SimpleNamespace

_CREATE_NO_WINDOW = 0x08000000

_ADAPTER_PATH = Path(__file__).resolve().parents[2] / "plugins" / "platforms" / "whatsapp" / "adapter.py"


def _adapter_callsites() -> list[tuple[int, str, set[str]]]:
    """Return (lineno, kind, kwarg-names) for every subprocess.run/Popen call.

    This is a static AST sweep of the adapter's source. The whole point of the
    regression is to keep *all* Windows-reachable spawn sites windowless, so we
    assert the invariant directly over the source rather than chasing one site
    at a time — otherwise the next unguarded spawn sneaks back in and the
    console-flash bug silently returns.
    """
    tree = ast.parse(_ADAPTER_PATH.read_text(encoding="utf-8"))
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr not in ("run", "Popen"):
            continue
        kwarg_names = {kw.arg for kw in node.keywords if kw.arg is not None}
        # A **windows_detach_popen_kwargs() splat also guards the spawn —
        # capture the splatted name so _is_guarded recognizes it.
        # A **windows_detach_popen_kwargs() splat also guards the spawn, and so
        # does a **_RUN_TEXT splat now that the shared kwargs dict carries
        # creationflags. Capture both the called-splat and bare-name-splat forms
        # so _is_guarded recognizes them.
        splat_names = {
            kw.value.func.id
            for kw in node.keywords
            if kw.arg is None and isinstance(kw.value, ast.Call)
            and isinstance(kw.value.func, ast.Name)
        } | {
            kw.value.id
            for kw in node.keywords
            if kw.arg is None and isinstance(kw.value, ast.Name)
        }
        sites.append((node.lineno, func.attr, kwarg_names | splat_names))
    return sites


def _is_guarded(kwarg_names: set[str]) -> bool:
    """A spawn is guarded if it sets hide flags or detaches on Windows."""
    return (
        "creationflags" in kwarg_names
        or "windows_detach_popen_kwargs" in kwarg_names
        or "_RUN_TEXT" in kwarg_names
    )


def test_every_whatsapp_adapter_spawn_hides_or_detaches_console():
    """Static sweep: every subprocess.run/Popen in the adapter must be guarded.

    Hides the console window on Windows (creationflags=windows_hide_flags) or
    detaches (Popen via windows_detach_popen_kwargs). This is the durable
    guard against the console-flash regression that kept recurring after
    every Hermes update reverted an uncommitted local patch.
    """
    sites = _adapter_callsites()
    assert sites, "no subprocess calls found — adapter may have been refactored"
    unguarded = [(ln, kind, kw) for (ln, kind, kw) in sites if not _is_guarded(kw)]
    assert not unguarded, (
        "unguarded subprocess spawns in whatsapp/adapter.py would flash a "
        f"console on Windows: {unguarded}"
    )


def test_check_whatsapp_requirements_probe_hides_console_window(monkeypatch):
    """Behavioral: the ~5-min node --version probe hides its window on Windows.

    This is the flasher John kept hitting — a node version probe spawned from
    the windowless pythonw gateway every ~5 minutes. It must carry
    creationflags=windows_hide_flags() so it never flashes a console.
    """
    from plugins.platforms.whatsapp import adapter as whatsapp_adapter

    captured = []

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="v20.0.0\n", stderr="")

    monkeypatch.setattr(whatsapp_adapter, "_IS_WINDOWS", True)
    monkeypatch.setattr(whatsapp_adapter, "windows_hide_flags", lambda: _CREATE_NO_WINDOW)
    monkeypatch.setattr(whatsapp_adapter.subprocess, "run", fake_run)

    assert whatsapp_adapter.check_whatsapp_requirements() is True

    node_spawns = [
        (cmd, kw) for cmd, kw in captured
        if cmd and cmd[-1] == "--version"
    ]
    assert node_spawns, f"no node --version probe captured: {captured}"
    _, kwargs = node_spawns[0]
    assert kwargs["creationflags"] == _CREATE_NO_WINDOW
    # Hide-only: the probe still captures stdout synchronously.
    assert kwargs["capture_output"] is True


def test_terminate_bridge_process_taskkill_hides_console_window(monkeypatch):
    """Behavioral: the bridge-termination taskkill hides its window on Windows."""
    from plugins.platforms.whatsapp import adapter as whatsapp_adapter

    captured = []

    def fake_run(cmd, **kwargs):
        captured.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    proc = SimpleNamespace(pid=1234)

    monkeypatch.setattr(whatsapp_adapter, "_IS_WINDOWS", True)
    monkeypatch.setattr(whatsapp_adapter, "windows_hide_flags", lambda: _CREATE_NO_WINDOW)
    monkeypatch.setattr(whatsapp_adapter.subprocess, "run", fake_run)

    whatsapp_adapter._terminate_bridge_process(proc, force=True)

    taskkills = [
        (cmd, kw) for cmd, kw in captured
        if cmd and "taskkill" in cmd
    ]
    assert taskkills, f"no taskkill spawn captured: {captured}"
    _, kwargs = taskkills[0]
    assert kwargs["creationflags"] == _CREATE_NO_WINDOW


def test_run_text_kwargs_carry_the_hide_flag():
    """_RUN_TEXT must keep creationflags, or every splatted spawn silently unguards.

    The sweep above treats a **_RUN_TEXT splat as guarded. That is only true
    while the shared dict actually sets creationflags, so pin it here: without
    this, deleting one line from _RUN_TEXT would turn five spawns back into
    flashers while the sweep still passed.
    """
    from plugins.platforms.whatsapp import adapter as whatsapp_adapter

    assert "creationflags" in whatsapp_adapter._RUN_TEXT


def test_no_spawn_passes_creationflags_twice():
    """A site may spell creationflags OR splat _RUN_TEXT, never both.

    Python raises TypeError on a duplicate keyword, and because these spawns sit
    inside try/except the failure surfaces as the command silently never running
    rather than as an error. Caught exactly that way while making this change.
    """
    tree = ast.parse(_ADAPTER_PATH.read_text(encoding="utf-8"))
    doubles = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in ("run", "Popen"):
            continue
        explicit = any(kw.arg == "creationflags" for kw in node.keywords)
        splat = any(
            kw.arg is None and isinstance(kw.value, ast.Name) and kw.value.id == "_RUN_TEXT"
            for kw in node.keywords
        )
        if explicit and splat:
            doubles.append(node.lineno)
    assert not doubles, f"creationflags passed twice (TypeError at runtime) at lines: {doubles}"
