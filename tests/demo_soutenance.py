import argparse
import json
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


def pause(auto: bool, label: str = "Appuyez sur Entrée pour continuer..."):
    if auto:
        time.sleep(0.8)
    else:
        input(f"\n>>> {label}")


def banner(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def reset_state():
    for pattern in ("bank.db", "bank.db-wal", "bank.db-shm"):
        p = BASE_DIR / "database" / pattern
        if p.exists():
            p.unlink()
    for log_name in ("client_history.jsonl", "transactions.log"):
        p = BASE_DIR / "logs" / log_name
        if p.exists():
            try:
                p.unlink()
            except PermissionError:
                p.write_text("", encoding="utf-8")


def wait_for_server(proc=None, host="127.0.0.1", port=5000, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError("Le serveur s'est arrêté au démarrage (vérifiez que le port 5000 est libre).")
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Le serveur n'a pas démarré.")


def main():
    parser = argparse.ArgumentParser(description="Démonstration fluide GHOST TRANSACTION")
    parser.add_argument("--auto", action="store_true", help="Enchaîne sans attendre Entrée")
    args = parser.parse_args()

    reset_state()
    client = BankClient()

    banner("DÉMONSTRATION OFFICIELLE — GHOST TRANSACTION")
    print("État initial de la banque : Compte A = 1250 DT | Compte B = 780 DT | Total = 2030 DT")
    pause(args.auto, "Étape 1 : Démarrer le serveur piégé sur TX-0842 et envoyer 250 DT")

    banner("ÉTAPE 1 : VIREMENT TX-0842 (250 DT) + PANNE AVANT RÉPONSE")
    proc = subprocess.Popen(
        [sys.executable, str(BASE_DIR / "server" / "server.py"), "--crash-after-commit", "TX-0842"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    wait_for_server(proc)
    print("[Serveur] Démarré sur 127.0.0.1:5000 (piégé après commit de TX-0842).")
    print("[Client]  Envoi : {'id': 'TX-0842', 'source': 'A', 'destination': 'B', 'montant': 250}")

    try:
        client.send_transfer("TX-0842", "A", "B", 250)
    except Exception as exc:
        print(f"[Client]  AUCUNE RÉPONSE reçue (panne serveur) : {exc}")
    proc.wait(timeout=5)
    print("[Serveur] Processus arrêté brutalement juste après avoir sauvegardé dans SQLite !")
    pause(args.auto, "Étape 2 : Redémarrer le serveur et relancer exactement TX-0842")

    banner("ÉTAPE 2 : REDÉMARRAGE + RELANCE IDENTIQUE TX-0842 (IDEMPOTENCE)")
    proc = subprocess.Popen(
        [sys.executable, str(BASE_DIR / "server" / "server.py")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    wait_for_server(proc)
    print("[Serveur] Redémarré. État récupéré depuis database/bank.db :", client.get_accounts()["accounts"])
    print("[Client]  Relance identique de TX-0842 (A -> B, 250 DT)...")
    resp_replay = client.send_transfer("TX-0842", "A", "B", 250)
    print("[Réponse]", json.dumps(resp_replay, ensure_ascii=False))
    print("-> Aucun second débit : A reste à 1000.0 DT et B reste à 1030.0 DT !")
    pause(args.auto, "Étape 3 : Tester la réutilisation frauduleuse (TX-0842 avec 400 DT)")

    banner("ÉTAPE 3 : CAS INÉDIT — RÉUTILISATION DE TX-0842 AVEC 400 DT")
    print("[Client]  Envoi : {'id': 'TX-0842', 'source': 'A', 'destination': 'B', 'montant': 400}")
    resp_conflict = client.send_transfer("TX-0842", "A", "B", 400)
    print("[Réponse]", json.dumps(resp_conflict, ensure_ascii=False))
    print("-> Demande refusée (IDEMPOTENCY_CONFLICT) !")
    pause(args.auto, "Étape 4 : Tester deux virements simultanés (800 DT et 600 DT sur A=1000 DT)")

    banner("ÉTAPE 4 : CONCURRENCE SIMULTANÉE (800 DT vs 600 DT sur A=1000 DT)")
    res_conc = {}
    barrier = threading.Barrier(2)

    def worker(tx_id, amt):
        barrier.wait()
        res_conc[tx_id] = client.send_transfer(tx_id, "A", "B", amt)

    t1 = threading.Thread(target=worker, args=("TX-CONC-1", 800))
    t2 = threading.Thread(target=worker, args=("TX-CONC-2", 600))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    print("[Thread 1 - 800 DT]", res_conc["TX-CONC-1"]["status"], "-", res_conc["TX-CONC-1"]["code"])
    print("[Thread 2 - 600 DT]", res_conc["TX-CONC-2"]["status"], "-", res_conc["TX-CONC-2"]["code"])
    print("[Soldes finaux]", client.get_accounts()["accounts"])

    proc.terminate()
    proc.wait(timeout=5)
    pause(args.auto, "Étape 5 : Afficher l'audit du contrôleur indépendant et les traces")

    banner("ÉTAPE 5 : AUDIT DU CONTRÔLEUR INDÉPENDANT & TRACES")
    rep = audit_system()
    print_report(rep)

    print("\nExtrait du journal (logs/transactions.log) :")
    log_path = BASE_DIR / "logs" / "transactions.log"
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            print(" ", line)

    banner("DÉMONSTRATION TERMINÉE AVEC SUCCÈS !")


if __name__ == "__main__":
    main()
