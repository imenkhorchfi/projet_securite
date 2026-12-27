import socket
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from client.client import BankClient
from controller.fault_controller import audit_system, print_report


def reset_state():
    for pattern in ("bank.db", "bank.db-wal", "bank.db-shm"):
        p = BASE_DIR / "database" / pattern
        if p.exists():
            p.unlink()
    hist = BASE_DIR / "logs" / "client_history.jsonl"
    if hist.exists():
        hist.unlink()


def wait_for_server(host="127.0.0.1", port=5000, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Le serveur n'a pas démarré dans le délai imparti.")


def run_test():
    reset_state()
    proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    try:
        wait_for_server()
        client = BankClient()

        print("[1] Premier virement TX-0842 : A (1250) -> B (780), 250 DT")
        r1 = client.send_transfer("TX-0842", "A", "B", 250)
        assert r1["status"] == "SUCCESS", r1
        assert r1["idempotent_replay"] is False
        assert r1["balances"] == {"A": 1000.0, "B": 1030.0}, r1

        print("[2] Relance identique TX-0842 : doit retourner le résultat sauvegardé sans 2e débit")
        r2 = client.send_transfer("TX-0842", "A", "B", 250)
        assert r2["status"] == "SUCCESS", r2
        assert r2["idempotent_replay"] is True
        assert r2["balances"] == {"A": 1000.0, "B": 1030.0}, r2

        print("[3] Réutilisation de TX-0842 avec un montant différent (300 DT) : doit être refusé")
        r3 = client.send_transfer("TX-0842", "A", "B", 300)
        assert r3["status"] == "REJECTED" and r3["code"] == "IDEMPOTENCY_CONFLICT", r3
        assert r3["balances"] == {"A": 1000.0, "B": 1030.0}, r3

        print("[4] Réutilisation de TX-0842 avec un destinataire différent (C) : doit être refusé")
        r4 = client.send_transfer("TX-0842", "A", "C", 250)
        assert r4["status"] == "REJECTED" and r4["code"] == "IDEMPOTENCY_CONFLICT", r4
        assert r4["balances"] == {"A": 1000.0, "B": 1030.0}, r4

    finally:
        proc.terminate()
        proc.wait(timeout=5)

    report = audit_system()
    print_report(report)
    assert report["valid"] is True
    print("test_duplicate.py : TOUS LES TESTS ONT RÉUSSI !")


if __name__ == "__main__":
    run_test()
