import argparse
import json
import os
import socket
import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from server.database import DEFAULT_DB_PATH, get_all_accounts, get_balance, init_db, seed_default_accounts
    from server.transaction import execute_transfer, logger, recover_partial_transactions
except ModuleNotFoundError:
    from database import DEFAULT_DB_PATH, get_all_accounts, get_balance, init_db, seed_default_accounts
    from transaction import execute_transfer, logger, recover_partial_transactions

HOST = "127.0.0.1"
PORT = 5000


def handle_request(
    request: dict,
    db_path: Path = DEFAULT_DB_PATH,
    partial_crash_tx: str = None,
    slow_sec: float = 0.0,
) -> dict:
    """Route une requête JSON vers la bonne fonction métier."""
    action = str(request.get("action", "")).upper()

    if action == "PING":
        return {"status": "OK", "message": "Serveur bancaire TCP opérationnel"}

    if action == "BALANCE":
        account_id = request.get("account")
        if not account_id:
            return {"status": "ERROR", "message": "Nom du compte manquant"}
        balance = get_balance(account_id, db_path)
        if balance is None:
            return {"status": "ERROR", "message": f"Compte '{account_id}' introuvable"}
        return {"status": "OK", "account": account_id, "balance": balance}

    if action == "ACCOUNTS":
        return {"status": "OK", "accounts": get_all_accounts(db_path)}

    if action == "TRANSFER":
        tx_id = request.get("id") or request.get("tx_id") or ""
        source = request.get("source", "")
        destination = request.get("destination", "")
        amount = request.get("montant") if "montant" in request else request.get("amount")
        is_partial = bool(partial_crash_tx and tx_id == partial_crash_tx)
        return execute_transfer(
            tx_id, source, destination, amount,
            db_path=db_path, partial_crash=is_partial, step_delay_sec=slow_sec
        )

    return {"status": "ERROR", "message": f"Action inconnue : {action}"}


def handle_client(
    conn: socket.socket,
    addr,
    db_path: Path,
    crash_after_commit_tx: str = None,
    partial_crash_tx: str = None,
    slow_sec: float = 0.0,
) -> None:
    """Gère un client TCP dans un thread dédié."""
    try:
        with conn, conn.makefile("r", encoding="utf-8") as reader:
            for line in reader:
                line = line.strip()
                if not line:
                    continue

                tx_id = ""
                try:
                    request = json.loads(line)
                    tx_id = str(request.get("id") or request.get("tx_id") or "")
                    response = handle_request(
                        request, db_path=db_path, partial_crash_tx=partial_crash_tx, slow_sec=slow_sec
                    )
                except json.JSONDecodeError:
                    response = {"status": "ERROR", "message": "Format JSON invalide"}

                # Simulation de panne APRÈS commit SQLite (ou panne partielle) et AVANT envoi de la réponse TCP
                if (crash_after_commit_tx and tx_id == crash_after_commit_tx) or (
                    partial_crash_tx and tx_id == partial_crash_tx
                ):
                    logger.critical(
                        "PANNE SIMULÉE sur %s (avant envoi de la réponse TCP) !", tx_id
                    )
                    os._exit(1)

                payload = json.dumps(response, ensure_ascii=False) + "\n"
                conn.sendall(payload.encode("utf-8"))
    except (ConnectionResetError, BrokenPipeError):
        logger.warning("Client %s déconnecté brutalement.", addr)
    except Exception as exc:
        logger.error("Erreur client %s : %s", addr, exc)


def start_server(
    host: str = HOST,
    port: int = PORT,
    db_path: Path = DEFAULT_DB_PATH,
    crash_after_commit_tx: str = None,
    partial_crash_tx: str = None,
    slow_sec: float = 0.0,
) -> None:
    """Initialise la base SQLite, répare d'éventuelles pannes partielles, puis démarre le serveur TCP."""
    init_db(db_path)
    seed_default_accounts(db_path)
    recover_partial_transactions(db_path)
    logger.info("Serveur démarré sur %s:%d (soldes=%s)", host, port, get_all_accounts(db_path))
    if crash_after_commit_tx:
        logger.warning("Mode simulation de panne après commit activé sur tx_id=%s", crash_after_commit_tx)
    if partial_crash_tx:
        logger.warning("Mode simulation de panne partielle (débit sans crédit) activé sur tx_id=%s", partial_crash_tx)

    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    try:
        server_socket.bind((host, port))
        server_socket.listen(20)
        while True:
            conn, addr = server_socket.accept()
            t = threading.Thread(
                target=handle_client,
                args=(conn, addr, db_path, crash_after_commit_tx, partial_crash_tx, slow_sec),
                daemon=True,
            )
            t.start()
    except KeyboardInterrupt:
        logger.info("Serveur arrêté proprement par l'utilisateur.")
    finally:
        server_socket.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Serveur bancaire TCP Ghost Transaction")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--crash-after-commit", dest="crash_tx", default=None,
                        help="Simule une panne juste après le commit de cet identifiant")
    parser.add_argument("--crash-partial", dest="partial_tx", default=None,
                        help="Simule une panne après débit de la source mais avant crédit de la destination")
    parser.add_argument("--slow-sec", type=float, default=0.0,
                        help="Délai (secondes) entre le débit source et le crédit destination pour arrêt manuel")
    args = parser.parse_args()
    start_server(
        host=args.host, port=args.port,
        crash_after_commit_tx=args.crash_tx,
        partial_crash_tx=args.partial_tx,
        slow_sec=args.slow_sec,
    )
