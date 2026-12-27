import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

try:
    from server.database import BASE_DIR, DEFAULT_DB_PATH, get_connection
except ModuleNotFoundError:
    from database import BASE_DIR, DEFAULT_DB_PATH, get_connection

LOG_PATH = BASE_DIR / "logs" / "transactions.log"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)


def setup_logger() -> logging.Logger:
    """Configure le logger Python pour écrire dans logs/transactions.log et dans la console."""
    logger = logging.getLogger("ghost_transaction")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", "%H:%M:%S")

        file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)
    return logger


logger = setup_logger()

# Verrou global pour synchroniser les threads côté serveur Python en complément du verrou SQLite
_tx_lock = threading.Lock()


def _fetch_balances_dict(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT account_id, balance FROM accounts ORDER BY account_id;").fetchall()
    return {row["account_id"]: float(row["balance"]) for row in rows}


def execute_transfer(
    tx_id: str,
    source: str,
    destination: str,
    amount: float,
    db_path: Path = DEFAULT_DB_PATH,
    partial_crash: bool = False,
    step_delay_sec: float = 0.0,
) -> dict:
    """
    Exécute un virement bancaire de manière atomique et idempotente dans SQLite.
    - Si tx_id est nouveau : valide les comptes/soldes, débite, crédite et enregistre le résultat.
    - Si tx_id existe déjà avec les mêmes paramètres : renvoie le résultat enregistré (replay).
    - Si tx_id existe déjà avec des paramètres différents : refuse la demande.
    """
    if not tx_id or not source or not destination:
        return {
            "tx_id": tx_id or "",
            "status": "REJECTED",
            "code": "INVALID_REQUEST",
            "idempotent_replay": False,
            "message": "Paramètres manquants (tx_id, source ou destination).",
        }

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return {
            "tx_id": tx_id,
            "status": "REJECTED",
            "code": "INVALID_AMOUNT",
            "idempotent_replay": False,
            "message": "Le montant doit être un nombre valide.",
        }

    with _tx_lock:
        conn = get_connection(db_path)
        try:
            # BEGIN IMMEDIATE pose un verrou d'écriture exclusif dès le début de la transaction
            conn.execute("BEGIN IMMEDIATE;")
            logger.info("Demande %s reçue (%s -> %s, %.2f DT)", tx_id, source, destination, amount)
            logger.info("Vérification de l'identifiant %s dans SQLite...", tx_id)

            # 1. Vérification d'idempotence dans la table transactions
            existing = conn.execute(
                "SELECT * FROM transactions WHERE tx_id = ?;",
                (tx_id,)
            ).fetchone()

            if existing is not None:
                same_params = (
                    existing["source"] == source
                    and existing["destination"] == destination
                    and abs(float(existing["amount"]) - amount) < 1e-9
                )
                if same_params:
                    saved_result = json.loads(existing["result_json"])
                    saved_result["idempotent_replay"] = True
                    conn.rollback()
                    logger.info(
                        "Doublon détecté pour %s (paramètres identiques) — retour du résultat sauvegardé sans second débit.",
                        tx_id,
                    )
                    return saved_result
                else:
                    balances = _fetch_balances_dict(conn)
                    conn.rollback()
                    logger.warning(
                        "Conflit d'idempotence sur %s : déjà utilisé avec (%s -> %s, %.2f DT).",
                        tx_id, existing["source"], existing["destination"], existing["amount"],
                    )
                    return {
                        "tx_id": tx_id,
                        "status": "REJECTED",
                        "code": "IDEMPOTENCY_CONFLICT",
                        "idempotent_replay": False,
                        "balances": balances,
                        "message": (
                            f"Identifiant {tx_id} déjà utilisé avec des paramètres différents "
                            f"({existing['source']} -> {existing['destination']}, {existing['amount']} DT)."
                        ),
                    }

            # 2. Validation des règles métier
            src_row = conn.execute(
                "SELECT balance FROM accounts WHERE account_id = ?;", (source,)
            ).fetchone()
            dst_row = conn.execute(
                "SELECT balance FROM accounts WHERE account_id = ?;", (destination,)
            ).fetchone()

            rejection_code = None
            rejection_msg = None

            if src_row is None or dst_row is None:
                rejection_code = "ACCOUNT_NOT_FOUND"
                rejection_msg = "Compte source ou destination introuvable."
            elif source == destination:
                rejection_code = "SAME_ACCOUNT"
                rejection_msg = "Le compte source et le compte destination doivent être différents."
            elif amount <= 0:
                rejection_code = "INVALID_AMOUNT"
                rejection_msg = "Le montant doit être strictement positif."
            elif float(src_row["balance"]) < amount:
                rejection_code = "INSUFFICIENT_FUNDS"
                rejection_msg = (
                    f"Solde insuffisant sur {source} "
                    f"(disponible={float(src_row['balance'])}, demandé={amount})."
                )

            if rejection_code is not None:
                balances = _fetch_balances_dict(conn)
                result = {
                    "tx_id": tx_id,
                    "status": "REJECTED",
                    "code": rejection_code,
                    "idempotent_replay": False,
                    "balances": balances,
                    "message": rejection_msg,
                }
                conn.execute(
                    """
                    INSERT INTO transactions (tx_id, source, destination, amount, status, message, result_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (tx_id, source, destination, amount, "REJECTED", rejection_msg, json.dumps(result)),
                )
                conn.commit()
                logger.warning("Virement %s refusé (%s) : %s", tx_id, rejection_code, rejection_msg)
                return result

            # 3. Exécution en deux temps si step_delay_sec > 0 ou partial_crash (sinon atomique directe)
            new_src_balance = float(src_row["balance"]) - amount
            new_dst_balance = float(dst_row["balance"]) + amount

            if partial_crash or step_delay_sec > 0:
                conn.execute(
                    "UPDATE accounts SET balance = ? WHERE account_id = ?;",
                    (new_src_balance, source),
                )
                partial_balances = _fetch_balances_dict(conn)
                msg_p = f"Transfert {tx_id} en cours : {source} débité ({amount} DT), {destination} en attente."
                partial_result = {
                    "tx_id": tx_id,
                    "status": "PARTIAL_PENDING",
                    "code": "PARTIAL_CRASH",
                    "idempotent_replay": False,
                    "balances": partial_balances,
                    "message": msg_p,
                }
                conn.execute(
                    """
                    INSERT INTO transactions (tx_id, source, destination, amount, status, message, result_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (tx_id, source, destination, amount, "PARTIAL_PENDING", msg_p, json.dumps(partial_result)),
                )
                conn.commit()
                logger.info(
                    "ÉTAPE 1/2 (%s) : %s débité (%.2f DT), %s pas encore crédité (%.2f DT)...",
                    tx_id, source, new_src_balance, destination, float(dst_row["balance"]),
                )

                if partial_crash:
                    logger.critical(
                        "PANNE PARTIELLE sur %s : %s débité (%.2f DT), %s NON crédité (%.2f DT) — réparation requise au redémarrage !",
                        tx_id, source, new_src_balance, destination, float(dst_row["balance"]),
                    )
                    return partial_result

                # Fenêtre de temps pour permettre à l'utilisateur d'arrêter le serveur en cours de virement
                time.sleep(step_delay_sec)

                conn.execute("BEGIN IMMEDIATE;")
                conn.execute(
                    "UPDATE accounts SET balance = ? WHERE account_id = ?;",
                    (new_dst_balance, destination),
                )
                balances = _fetch_balances_dict(conn)
                msg = f"Virement de {amount} DT de {source} vers {destination} effectué."
                result = {
                    "tx_id": tx_id,
                    "status": "SUCCESS",
                    "code": "OK",
                    "idempotent_replay": False,
                    "balances": balances,
                    "message": msg,
                }
                conn.execute(
                    "UPDATE transactions SET status = 'SUCCESS', message = ?, result_json = ? WHERE tx_id = ?;",
                    (msg, json.dumps(result), tx_id),
                )
                conn.commit()
                logger.info("ÉTAPE 2/2 (%s) : %s crédité. Soldes=%s", tx_id, destination, balances)
                return result

            conn.execute(
                "UPDATE accounts SET balance = ? WHERE account_id = ?;",
                (new_src_balance, source),
            )
            conn.execute(
                "UPDATE accounts SET balance = ? WHERE account_id = ?;",
                (new_dst_balance, destination),
            )

            balances = _fetch_balances_dict(conn)
            msg = f"Virement de {amount} DT de {source} vers {destination} effectué."
            result = {
                "tx_id": tx_id,
                "status": "SUCCESS",
                "code": "OK",
                "idempotent_replay": False,
                "balances": balances,
                "message": msg,
            }

            conn.execute(
                """
                INSERT INTO transactions (tx_id, source, destination, amount, status, message, result_json)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (tx_id, source, destination, amount, "SUCCESS", msg, json.dumps(result)),
            )

            # Validation atomique sur disque (débit + crédit + journal)
            conn.commit()
            logger.info("Exécution et enregistrement SQLite validés (COMMIT) pour %s (%.2f DT). Soldes=%s", tx_id, amount, balances)
            return result

        except Exception as exc:
            conn.rollback()
            logger.error("Erreur lors du traitement de %s : %s", tx_id, exc)
            return {
                "tx_id": tx_id,
                "status": "ERROR",
                "code": "INTERNAL_ERROR",
                "idempotent_replay": False,
                "message": str(exc),
            }
        finally:
            conn.close()


def recover_partial_transactions(db_path: Path = DEFAULT_DB_PATH) -> int:
    """
    Appelé au démarrage du serveur : répare toute transaction interrompue
    après le débit de la source mais avant le crédit de la destination (PARTIAL_PENDING).
    """
    with _tx_lock:
        conn = get_connection(db_path)
        repaired = 0
        try:
            conn.execute("BEGIN IMMEDIATE;")
            pending = conn.execute(
                "SELECT * FROM transactions WHERE status = 'PARTIAL_PENDING';"
            ).fetchall()

            for row in pending:
                tx_id = row["tx_id"]
                src = row["source"]
                dst = row["destination"]
                amt = float(row["amount"])

                conn.execute(
                    "UPDATE accounts SET balance = balance + ? WHERE account_id = ?;",
                    (amt, dst),
                )
                balances = _fetch_balances_dict(conn)
                msg = f"Virement de {amt} DT de {src} vers {dst} effectué (réparé après panne partielle)."
                final_result = {
                    "tx_id": tx_id,
                    "status": "SUCCESS",
                    "code": "OK",
                    "idempotent_replay": False,
                    "balances": balances,
                    "message": msg,
                }
                conn.execute(
                    "UPDATE transactions SET status = 'SUCCESS', message = ?, result_json = ? WHERE tx_id = ?;",
                    (msg, json.dumps(final_result), tx_id),
                )
                repaired += 1
                logger.info(
                    "RÉPARATION AU REDÉMARRAGE pour %s : %s crédité (+%.2f DT). Soldes réparés=%s",
                    tx_id, dst, amt, balances,
                )

            conn.commit()
            return repaired
        except Exception as exc:
            conn.rollback()
            logger.error("Erreur lors de la réparation après panne partielle : %s", exc)
            return 0
        finally:
            conn.close()
