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
from server.database import DEFAULT_DB_PATH, get_all_accounts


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
            with socket.create_connection((host, port), timeout=0.4):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Le serveur n'a pas démarré.")


def run_test():
    reset_state()
    client = BankClient()

    print("[1] Démarrage du serveur avec panne partielle (--crash-partial TX-0842)...")
    proc1 = subprocess.Popen([
        sys.executable, str(BASE_DIR / "server" / "server.py"),
        "--crash-partial", "TX-0842"
    ])
    wait_for_server()

    crashed = False
    try:
        client.send_transfer("TX-0842", "A", "B", 250)
    except Exception as exc:
        crashed = True
        print(f"    -> Panne survenue avant réponse : {exc}")

    assert crashed
    proc1.wait(timeout=5)

    # Vérifier qu'en base, A a bien été débité (1000) mais B n'a PAS encore reçu (780) !
    mid_balances = get_all_accounts(DEFAULT_DB_PATH)
    print(f"[2] État SQLite pendant la panne (A débité, B non crédité) : {mid_balances}")
    assert mid_balances == {"A": 1000.0, "B": 780.0}, f"Attendu A=1000, B=780, obtenu {mid_balances}"

    print("[3] Redémarrage normal du serveur (réparation automatique au démarrage)...")
    proc2 = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    try:
        wait_for_server()
        repaired_balances = client.get_accounts()["accounts"]
        print(f"    -> Soldes réparés après redémarrage : {repaired_balances}")
        assert repaired_balances == {"A": 1000.0, "B": 1030.0}

        print("[4] Relance de TX-0842 par le client (idempotence)...")
        resp = client.send_transfer("TX-0842", "A", "B", 250)
        print("    -> Réponse :", resp)
        assert resp["status"] == "SUCCESS"
        assert resp["idempotent_replay"] is True
        assert resp["balances"] == {"A": 1000.0, "B": 1030.0}
    finally:
        proc2.terminate()
        proc2.wait(timeout=5)

    report = audit_system()
    print_report(report)
    assert report["valid"] is True
    print("test_partial_failure.py : RÉUSSI !")


if __name__ == "__main__":
    run_test()
