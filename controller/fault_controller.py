import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from server.database import DEFAULT_DB_PATH, get_connection

DEFAULT_HISTORY_PATH = BASE_DIR / "logs" / "client_history.jsonl"


def audit_system(
    initial_balances: dict = None,
    db_path: Path = DEFAULT_DB_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
) -> dict:
    """
    Contrôleur indépendant d'audit.
    Vérifie :
    1. L'unicité des débits dans SQLite (aucun doublon sur tx_id).
    2. L'exactitude des soldes (recalcul depuis l'état initial + transactions SUCCESS).
    3. La conservation du montant total de la banque.
    4. La correspondance entre l'historique client et la base SQLite.
    """
    if initial_balances is None:
        initial_balances = {"A": 1250.0, "B": 780.0}

    errors = []
    conn = get_connection(db_path)
    try:
        db_accounts = {
            row["account_id"]: float(row["balance"])
            for row in conn.execute("SELECT account_id, balance FROM accounts ORDER BY account_id;").fetchall()
        }
        db_txs = conn.execute("SELECT * FROM transactions ORDER BY created_at, tx_id;").fetchall()
    finally:
        conn.close()

    # 1. Unicité des identifiants et recalcul indépendant des soldes
    recomputed = dict(initial_balances)
    for acc in db_accounts:
        recomputed.setdefault(acc, 0.0)

    tx_by_id = {}
    committed_count = 0
    rejected_count = 0

    for tx in db_txs:
        tx_id = tx["tx_id"]
        if tx_id in tx_by_id:
            errors.append(f"Doublon détecté en base pour tx_id={tx_id}")
        tx_by_id[tx_id] = tx

        if tx["status"] == "SUCCESS":
            committed_count += 1
            src = tx["source"]
            dst = tx["destination"]
            amt = float(tx["amount"])
            recomputed[src] = recomputed.get(src, 0.0) - amt
            recomputed[dst] = recomputed.get(dst, 0.0) + amt
            if recomputed[src] < 0:
                errors.append(f"Solde négatif détecté sur {src} après {tx_id}")
        else:
            rejected_count += 1

    # 2. Cohérence des soldes entre recalcul et table accounts
    if recomputed != db_accounts:
        errors.append(f"Incohérence des soldes : recalculés={recomputed}, base={db_accounts}")

    # 3. Conservation du montant total
    initial_total = sum(initial_balances.values())
    recomputed_total = sum(recomputed.values())
    db_total = sum(db_accounts.values())
    if abs(initial_total - recomputed_total) > 1e-6 or abs(initial_total - db_total) > 1e-6:
        errors.append(
            f"Violation de conservation du total : initial={initial_total}, "
            f"recalculé={recomputed_total}, base={db_total}"
        )

    # 4. Vérification croisée avec l'historique des demandes clients
    client_requests = []
    no_response_txs = []
    conflict_count = 0

    if history_path.exists():
        with open(history_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                client_requests.append(rec)
                tx_id = rec["tx_id"]
                if tx_id not in tx_by_id:
                    errors.append(f"Demande client absente de la base : {tx_id}")
                    continue

                db_tx = tx_by_id[tx_id]
                same_params = (
                    db_tx["source"] == rec["source"]
                    and db_tx["destination"] == rec["destination"]
                    and abs(float(db_tx["amount"]) - float(rec["amount"])) < 1e-9
                )
                if not same_params:
                    if rec["outcome_status"] != "REJECTED" or rec["detail"] != "IDEMPOTENCY_CONFLICT":
                        errors.append(f"Conflit d'idempotence non refusé pour {tx_id}")
                    else:
                        conflict_count += 1

                if rec["outcome_status"] == "NO_RESPONSE":
                    no_response_txs.append(tx_id)

    report = {
        "valid": len(errors) == 0,
        "initial_balances": initial_balances,
        "recomputed_balances": recomputed,
        "db_balances": db_accounts,
        "initial_total": initial_total,
        "final_total": db_total,
        "committed_transactions": committed_count,
        "rejected_transactions": rejected_count,
        "client_requests_count": len(client_requests),
        "conflicts_blocked": conflict_count,
        "no_response_recovered": no_response_txs,
        "errors": errors,
    }
    return report


def print_report(report: dict) -> None:
    print("=" * 66)
    print("        RAPPORT DU CONTRÔLEUR INDÉPENDANT (FAULT CONTROLLER)      ")
    print("=" * 66)
    print(f"Transactions validées (SUCCESS) : {report['committed_transactions']}")
    print(f"Transactions refusées (REJECTED): {report['rejected_transactions']}")
    print(f"Requêtes clients enregistrées   : {report['client_requests_count']}")
    print(f"Conflits d'idempotence bloqués  : {report['conflicts_blocked']}")
    print(f"Pannes sans réponse récupérées  : {report['no_response_recovered']}")
    print(f"Soldes initiaux                 : {report['initial_balances']} (Total = {report['initial_total']} DT)")
    print(f"Soldes recalculés               : {report['recomputed_balances']}")
    print(f"Soldes en base SQLite           : {report['db_balances']} (Total = {report['final_total']} DT)")
    if report["valid"]:
        print("VERDICT : [VALIDE] Unicité des débits, soldes et conservation du total OK.")
    else:
        print("VERDICT : [ÉCHEC] Anomalies détectées :")
        for err in report["errors"]:
            print("  -", err)
    print("=" * 66)


if __name__ == "__main__":
    rep = audit_system()
    print_report(rep)
    sys.exit(0 if rep["valid"] else 1)
