"""Source-order contracts with a deterministic, in-memory update interlock model."""
from pathlib import Path
from threading import Event, Lock, Thread

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop" / "src-tauri" / "src"


def text_between(source, opening, end):
    return source.split(opening, 1)[1].split(end, 1)[0]


def emulate_request_queued_before_reservation(command, read_exceptions, rechecks_under_lock):
    """Schedule a request behind a fake Manager; there are no actual writes."""
    manager = Lock()
    initial_admission = Event()
    installer_reserved = Event()
    outcomes = []

    def queued_request():
        if installer_reserved.is_set() and command not in read_exceptions:
            outcomes.append("blocked early")
            initial_admission.set()
            return
        initial_admission.set()
        with manager:
            if rechecks_under_lock and installer_reserved.is_set() and command not in read_exceptions:
                outcomes.append("blocked under lock")
            else:
                outcomes.append("sent to fake manager")

    with manager:
        worker = Thread(target=queued_request, daemon=True)
        worker.start()
        assert initial_admission.wait(2)
        installer_reserved.set()
    worker.join(2)
    assert not worker.is_alive()
    return outcomes


def test_queued_component_change_does_not_use_a_stale_admission():
    rust = (DESKTOP / "main.rs").read_text(encoding="utf-8")
    gate = text_between(rust, "fn ensure_management_allowed(", "#[tauri::command]")
    manage = text_between(rust, "async fn manage(", "#[tauri::command]")
    assert 'signed_updates::is_installing()' in gate
    assert 'matches!(command, "status" | "logs")' in gate
    lock = manage.index("let mut bridge = state.0.lock()")
    write = manage.index("bridge.call(&command,args)")
    guard = "ensure_management_allowed(&command)?;"
    assert manage.index(guard) < lock < manage.rindex(guard) < write
    rechecks = guard in manage[lock:write]
    for command in ("provider_install", "provider_upgrade_remote", "configure"):
        assert emulate_request_queued_before_reservation(command, {"status", "logs"}, rechecks) == [
            "blocked under lock"
        ]
    for command in ("status", "logs"):
        assert emulate_request_queued_before_reservation(command, {"status", "logs"}, rechecks) == [
            "sent to fake manager"
        ]


def test_reservation_and_first_preflight_share_manager_lock_without_locking_download():
    rust = (DESKTOP / "signed_updates.rs").read_text(encoding="utf-8")
    install = rust.split("pub async fn signed_update_install(", 1)[1]
    reservation = text_between(install, "let (_reservation, ready) = {", "(reservation, ready)")
    assert reservation.index("backend.0.lock()") < reservation.index("InstallReservation::reserve()")
    assert reservation.index("InstallReservation::reserve()") < reservation.index('bridge.call("update_preflight"')
    assert install.index("(reservation, ready)") < install.index("update.download(")
    assert install.index("update.download(") < install.rindex('call("update_preflight"')
    assert install.rindex('call("update_preflight"') < install.index("update.install(bytes)")


def test_autostart_uses_the_same_interlock_before_accessing_the_run_entry():
    rust = (DESKTOP / "main.rs").read_text(encoding="utf-8")
    autostart = text_between(rust, "fn autostart(", "#[tauri::command]")
    assert autostart.index("state.0.lock()") < autostart.index('ensure_management_allowed("configure")')
    assert autostart.index('ensure_management_allowed("configure")') < autostart.index("RegKey::predef")
    assert autostart.index("RegKey::predef") < autostart.index('bridge.call("configure"')
