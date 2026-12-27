import argparse
import json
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
    raise RuntimeError("Le serveur n'a pas démarré à temps.")


def main():
    parser = argparse.ArgumentParser(description="Exécuter un scénario paramétrable (cas inédit du professeur)")
    parser.add_argument("--tx-id", default="TX-0842", help="Identifiant unique de transaction")
    parser.add_argument("--source", default="A", help="Compte source")
    parser.add_argument("--destination", default="B", help="Compte destination")
    parser.add_argument("--amount", type=float, default=250.0, help="Montant initial")
    parser.add_argument("--repeat", type=int, default=2, help="Nombre d'envois identiques")
    parser.add_argument("--crash", choices=["none", "after_commit"], default="none",
                        help="Moment de simulation de panne sur le 1er envoi")
    parser.add_argument("--conflict-amount", type=float, default=400.0,
                        help="Montant différent envoyé à la fin pour tester le blocage de conflit")
    args = parser.parse_args()

    reset_state()
    client = BankClient()

    cmd = [sys.executable, str(BASE_DIR / "server" / "server.py")]
    if args.crash == "after_commit":
        cmd += ["--crash-after-commit", args.tx_id]

    proc = subprocess.Popen(cmd)
    wait_for_server()

    try:
        for i in range(1, args.repeat + 1):
            print(f"\n[Envoi {i}/{args.repeat}] {args.tx_id} : {args.source} -> {args.destination}, {args.amount} DT")
            try:
                resp = client.send_transfer(args.tx_id, args.source, args.destination, args.amount)
                print("Réponse :", json.dumps(resp, ensure_ascii=False))
            except Exception as exc:
                print(f"Panne détectée côté client : {exc}")
                proc.wait(timeout=5)
                print("Redémarrage du serveur après la panne...")
                proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
                wait_for_server()

        if args.conflict_amount is not None:
            print(f"\n[Test Conflit] Réutilisation de {args.tx_id} avec montant={args.conflict_amount} DT")
            resp_c = client.send_transfer(args.tx_id, args.source, args.destination, args.conflict_amount)
            print("Réponse :", json.dumps(resp_c, ensure_ascii=False))
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)

    print("\n--- Audit final ---")
    rep = audit_system()
    print_report(rep)


if __name__ == "__main__":
    main()
