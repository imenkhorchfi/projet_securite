import socket
import subprocess
import sys
import threading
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

        print("[1] Concurrence critique : A=1250 DT, envoi simultané de 800 DT et 600 DT...")
        results = {}
        barrier = threading.Barrier(2)

        def worker(tx_id, amount):
            barrier.wait()  # Force les 2 threads à envoyer exactement au même instant
            results[tx_id] = client.send_transfer(tx_id, "A", "B", amount)

        t1 = threading.Thread(target=worker, args=("TX-RACE-1", 800))
        t2 = threading.Thread(target=worker, args=("TX-RACE-2", 600))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        print("    -> TX-RACE-1 (800 DT) :", results["TX-RACE-1"]["status"], results["TX-RACE-1"]["code"])
        print("    -> TX-RACE-2 (600 DT) :", results["TX-RACE-2"]["status"], results["TX-RACE-2"]["code"])

        statuses = {results["TX-RACE-1"]["status"], results["TX-RACE-2"]["status"]}
        assert statuses == {"SUCCESS", "REJECTED"}, f"Un seul virement doit passer ! Obtenu : {results}"

        print("[2] Vérification des soldes après concurrence...")
        accs = client.get_accounts()["accounts"]
        print("    -> Soldes finaux :", accs)
        assert accs["A"] >= 0, "Le solde de A ne doit jamais devenir négatif !"
        assert accs["A"] + accs["B"] == 2030.0, "Le total doit rester conservé à 2030 DT !"
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    report = audit_system()
    print_report(report)
    assert report["valid"] is True
    print("test_concurrency.py : TOUS LES TESTS ONT RÉUSSI !")


if __name__ == "__main__":
    run_test()
