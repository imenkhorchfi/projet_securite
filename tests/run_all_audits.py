import json
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from client.client import BankClient
from controller.fault_controller import audit_system

LOG_FILE = BASE_DIR / "logs" / "transactions.log"
REPORT_MD = BASE_DIR / "reports" / "audit_report.md"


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
    raise RuntimeError("Le serveur n'a pas démarré.")


def read_log_tail(start_line: int) -> str:
    if not LOG_FILE.exists():
        return ""
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[start_line:])


def current_log_count() -> int:
    if not LOG_FILE.exists():
        return 0
    return len(LOG_FILE.read_text(encoding="utf-8").splitlines())


def main():
    BASE_DIR.joinpath("reports").mkdir(exist_ok=True)
    if LOG_FILE.exists():
        LOG_FILE.unlink()

    sheets = []
    client = BankClient()

    # ------------------------------------------------------------------
    # TEST 1 : Virement normal (A -> B, 250 DT)
    # ------------------------------------------------------------------
    reset_state()
    l0 = current_log_count()
    proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    wait_for_server()
    before = client.get_accounts()["accounts"]
    r1 = client.send_transfer("TX-0842", "A", "B", 250)
    after = client.get_accounts()["accounts"]
    proc.terminate()
    proc.wait(timeout=5)
    ok1 = (r1["status"] == "SUCCESS" and after == {"A": 1000.0, "B": 1030.0})
    sheets.append({
        "nom": "TEST 1 : Virement normal",
        "objectif": "Vérifier qu'un virement valide débite A et crédite B correctement.",
        "entree": '{"action": "TRANSFER", "id": "TX-0842", "source": "A", "destination": "B", "montant": 250}',
        "attendu": "status=SUCCESS, A=1000.0 DT, B=1030.0 DT",
        "obtenu": json.dumps(r1, ensure_ascii=False),
        "traces": read_log_tail(l0),
        "avant": str(before),
        "apres": str(after),
        "conclusion": "RÉUSSI" if ok1 else "ÉCHOUÉ",
    })

    # ------------------------------------------------------------------
    # TEST 2 : Demande répétée (Idempotence)
    # ------------------------------------------------------------------
    l0 = current_log_count()
    proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    wait_for_server()
    before = client.get_accounts()["accounts"]
    r2 = client.send_transfer("TX-0842", "A", "B", 250)
    after = client.get_accounts()["accounts"]
    proc.terminate()
    proc.wait(timeout=5)
    ok2 = (r2["status"] == "SUCCESS" and r2["idempotent_replay"] is True and after == {"A": 1000.0, "B": 1030.0})
    sheets.append({
        "nom": "TEST 2 : Demande répétée (Idempotence)",
        "objectif": "Vérifier qu'un deuxième envoi identique ne provoque aucun second débit.",
        "entree": '{"action": "TRANSFER", "id": "TX-0842", "source": "A", "destination": "B", "montant": 250}',
        "attendu": "status=SUCCESS, idempotent_replay=true, soldes inchangés (A=1000.0, B=1030.0)",
        "obtenu": json.dumps(r2, ensure_ascii=False),
        "traces": read_log_tail(l0),
        "avant": str(before),
        "apres": str(after),
        "conclusion": "RÉUSSI" if ok2 else "ÉCHOUÉ",
    })

    # ------------------------------------------------------------------
    # TEST 3 & CAS INÉDIT : Identifiant réutilisé avec montant 400 DT
    # ------------------------------------------------------------------
    l0 = current_log_count()
    proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    wait_for_server()
    before = client.get_accounts()["accounts"]
    r3 = client.send_transfer("TX-0842", "A", "B", 400)
    r3b = client.send_transfer("TX-0842", "A", "C", 250)
    after = client.get_accounts()["accounts"]
    proc.terminate()
    proc.wait(timeout=5)
    ok3 = (r3["code"] == "IDEMPOTENCY_CONFLICT" and r3b["code"] == "IDEMPOTENCY_CONFLICT" and after == {"A": 1000.0, "B": 1030.0})
    sheets.append({
        "nom": "TEST 3 & CAS INÉDIT : Réutilisation de TX-0842 avec 400 DT (et destinataire C)",
        "objectif": "Vérifier que réutiliser TX-0842 avec un montant ou destinataire différent est refusé.",
        "entree": "1) TX-0842 (A->B, 400 DT)  |  2) TX-0842 (A->C, 250 DT)",
        "attendu": "status=REJECTED, code=IDEMPOTENCY_CONFLICT, soldes inchangés (A=1000.0, B=1030.0)",
        "obtenu": f"1) {json.dumps(r3, ensure_ascii=False)}\n2) {json.dumps(r3b, ensure_ascii=False)}",
        "traces": read_log_tail(l0),
        "avant": str(before),
        "apres": str(after),
        "conclusion": "RÉUSSI" if ok3 else "ÉCHOUÉ",
    })

    # ------------------------------------------------------------------
    # TEST 4 : Panne du serveur après commit, avant réponse + reprise
    # ------------------------------------------------------------------
    reset_state()
    l0 = current_log_count()
    proc_crash = subprocess.Popen([
        sys.executable, str(BASE_DIR / "server" / "server.py"),
        "--crash-after-commit", "TX-0842"
    ])
    wait_for_server()
    before = client.get_accounts()["accounts"]
    err_msg = ""
    try:
        client.send_transfer("TX-0842", "A", "B", 250)
    except Exception as exc:
        err_msg = str(exc)
    proc_crash.wait(timeout=5)

    proc_rec = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    wait_for_server()
    r4 = client.send_transfer("TX-0842", "A", "B", 250)
    after = client.get_accounts()["accounts"]
    audit4 = audit_system()
    proc_rec.terminate()
    proc_rec.wait(timeout=5)
    ok4 = (err_msg != "" and r4["status"] == "SUCCESS" and r4["idempotent_replay"] is True
           and after == {"A": 1000.0, "B": 1030.0} and audit4["valid"] is True)
    sheets.append({
        "nom": "TEST 4 : Panne serveur avant réponse + redémarrage",
        "objectif": "Simuler un crash après commit SQLite et vérifier la récupération sans double débit.",
        "entree": "TX-0842 (A->B, 250 DT) avec --crash-after-commit TX-0842, puis relance après redémarrage",
        "attendu": "1er envoi sans réponse (crash), relance retourne SUCCESS + idempotent_replay=true, A=1000.0, B=1030.0",
        "obtenu": f"1er envoi: {err_msg}\nRelance: {json.dumps(r4, ensure_ascii=False)}\nAudit valid={audit4['valid']}",
        "traces": read_log_tail(l0),
        "avant": str(before),
        "apres": str(after),
        "conclusion": "RÉUSSI" if ok4 else "ÉCHOUÉ",
    })

    # ------------------------------------------------------------------
    # TEST 5 : Concurrence simultanée (800 DT vs 600 DT sur 1250 DT)
    # ------------------------------------------------------------------
    reset_state()
    l0 = current_log_count()
    proc = subprocess.Popen([sys.executable, str(BASE_DIR / "server" / "server.py")])
    wait_for_server()
    before = client.get_accounts()["accounts"]
    res_conc = {}
    barrier = threading.Barrier(2)

    def worker(tx_id, amt):
        barrier.wait()
        res_conc[tx_id] = client.send_transfer(tx_id, "A", "B", amt)

    t1 = threading.Thread(target=worker, args=("TX-RACE-1", 800))
    t2 = threading.Thread(target=worker, args=("TX-RACE-2", 600))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    after = client.get_accounts()["accounts"]
    audit5 = audit_system()
    proc.terminate()
    proc.wait(timeout=5)
    statuses = {res_conc["TX-RACE-1"]["status"], res_conc["TX-RACE-2"]["status"]}
    ok5 = (statuses == {"SUCCESS", "REJECTED"} and after["A"] >= 0 and (after["A"] + after["B"]) == 2030.0 and audit5["valid"])
    sheets.append({
        "nom": "TEST 5 : Concurrence (800 DT et 600 DT simultanés sur A=1250 DT)",
        "objectif": "Vérifier qu'un seul virement passe et qu'aucun solde négatif n'est possible.",
        "entree": "2 threads simultanés : TX-RACE-1 (800 DT) et TX-RACE-2 (600 DT)",
        "attendu": "Un SUCCESS et un REJECTED (INSUFFICIENT_FUNDS), total conservé = 2030.0 DT",
        "obtenu": json.dumps(res_conc, ensure_ascii=False),
        "traces": read_log_tail(l0),
        "avant": str(before),
        "apres": str(after),
        "conclusion": "RÉUSSI" if ok5 else "ÉCHOUÉ",
    })

    # Génération du rapport Markdown réel
    md = [
        "# Fiches d'Audit des Tests — GHOST TRANSACTION",
        f"\nGénéré automatiquement après exécution réelle le `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`.\n",
    ]
    for s in sheets:
        md.append(f"## {s['nom']}")
        md.append(f"- **Objectif** : {s['objectif']}")
        md.append(f"- **Entrée exacte** : `{s['entree']}`")
        md.append(f"- **Résultat attendu** : {s['attendu']}")
        md.append(f"- **Soldes avant** : `{s['avant']}`")
        md.append(f"- **Soldes après** : `{s['apres']}`")
        md.append(f"- **Résultat réellement obtenu** :\n```json\n{s['obtenu']}\n```")
        md.append(f"- **Traces produites (`logs/transactions.log`)** :\n```text\n{s['traces']}\n```")
        md.append(f"- **Conclusion** : **{s['conclusion']}**\n")

    REPORT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"Rapport d'audit généré : {REPORT_MD}")
    for s in sheets:
        print(f" - {s['nom']} -> {s['conclusion']}")
        if s["conclusion"] != "RÉUSSI":
            sys.exit(1)


if __name__ == "__main__":
    main()
