import sqlite3
from pathlib import Path

# Chemin par défaut vers le fichier de base de données SQLite :
# On part du dossier actuel (server/database.py) -> parent (server/) -> parent (ghost-transaction/) -> database/bank.db
BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "database" / "bank.db"


def get_connection(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """
    Ouvre et retourne une connexion vers la base de données SQLite.
    - timeout=10.0 : attend jusqu'à 10 secondes si une autre requête écrit en même temps.
    - row_factory = sqlite3.Row : permet d'accéder aux colonnes par leur nom (ex: ligne['balance']).
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=FULL;")
    return conn


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    """
    Crée les tables 'accounts' et 'transactions' si elles n'existent pas encore.
    """
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    balance REAL NOT NULL CHECK (balance >= 0)
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS transactions (
                    tx_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    destination TEXT NOT NULL,
                    amount REAL NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
    finally:
        conn.close()


def create_account(account_id: str, initial_balance: float, db_path: Path = DEFAULT_DB_PATH) -> bool:
    """
    Crée un compte bancaire s'il n'existe pas déjà.
    Retourne True si le compte vient d'être créé, False s'il existait déjà.
    (On utilise INSERT OR IGNORE pour ne jamais écraser un solde existant au redémarrage.)
    """
    if initial_balance < 0:
        raise ValueError("Le solde initial ne peut pas être négatif.")

    conn = get_connection(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO accounts (account_id, balance) VALUES (?, ?);",
                (account_id, float(initial_balance))
            )
            return cursor.rowcount == 1
    finally:
        conn.close()


def seed_default_accounts(db_path: Path = DEFAULT_DB_PATH) -> None:
    """
    Initialise les comptes de démonstration du sujet s'ils n'existent pas encore :
    - Compte A : 1250 DT
    - Compte B : 780 DT
    """
    create_account("A", 1250.0, db_path)
    create_account("B", 780.0, db_path)


def get_balance(account_id: str, db_path: Path = DEFAULT_DB_PATH):
    """
    Retourne le solde actuel d'un compte (float), ou None si le compte n'existe pas.
    """
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT balance FROM accounts WHERE account_id = ?;",
            (account_id,)
        ).fetchone()
        return float(row["balance"]) if row is not None else None
    finally:
        conn.close()


def get_all_accounts(db_path: Path = DEFAULT_DB_PATH) -> dict:
    """
    Retourne un dictionnaire {account_id: balance} de tous les comptes triés par nom.
    """
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT account_id, balance FROM accounts ORDER BY account_id;"
        ).fetchall()
        return {row["account_id"]: float(row["balance"]) for row in rows}
    finally:
        conn.close()


# Petit test direct quand on lance : python server/database.py
if __name__ == "__main__":
    init_db()
    seed_default_accounts()
    comptes = get_all_accounts()
    print("Comptes enregistrés :", comptes)
    print("Solde du compte A :", get_balance("A"), "DT")
    print("Solde du compte B :", get_balance("B"), "DT")
    print("Solde d'un compte inexistant Z :", get_balance("Z"))
