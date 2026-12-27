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
    client = BankClient()

    print("[1] Démarrage du serveur avec panne simulée après commit de TX-0842...")
    proc1 = subprocess.Popen([
        sys.executable, str(BASE_DIR / "server" / "server.py"),
        "--crash-after-commit", "TX-0842"
    ])
    wait_for_server()

    crashed = False
    try:
        client.send_transfer("TX-0842", "A", "B", 250)
    except Exception as exc:
        crashed = True
        print(f"    -> Panne bien détectée côté client (aucune réponse) : {exc}")

    assert crashed, "Le serveur devait tomber en panne avant d'envoyer la réponse !"
    exit_code = proc1.wait(timeout=5)
    assert exit_code != 0, f"Code de sortie attendu != 0, obtenu {exit_code}"

    print("[2] Redémarrage normal du serveur (récupération depuis SQLite)...")
    proc2 = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    try:
        wait_for_server()
        print("[3] Le client renvoie exactement TX-0842 (A -> B, 250 DT)...")
        resp = client.send_transfer("TX-0842", "A", "B", 250)
        print("    -> Réponse reçue :", resp)
        assert resp["status"] == "SUCCESS"
        assert resp["idempotent_replay"] is True
        assert resp["balances"] == {"A": 1000.0, "B": 1030.0}
    finally:
        proc2.terminate()
        proc2.wait(timeout=5)

    report = audit_system()
    print_report(report)
    assert report["valid"] is True
    assert "TX-0842" in report["no_response_recovered"]
    print("test_failure.py : TOUS LES TESTS ONT RÉUSSI !")


if __name__ == "__main__":
    run_test()
