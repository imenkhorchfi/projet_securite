import argparse
import json
import socket
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HISTORY_PATH = BASE_DIR / "logs" / "client_history.jsonl"

_history_lock = threading.Lock()


class BankClient:
    """Client TCP pour communiquer avec le serveur bancaire et journaliser les demandes."""

    def __init__(self, host: str = "127.0.0.1", port: int = 5000, timeout: float = 5.0,
                 history_path: Path = DEFAULT_HISTORY_PATH):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.history_path = history_path

    def send_request(self, payload: dict) -> dict:
        """Envoie une requête JSON sur TCP et retourne la réponse JSON."""
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
            message = json.dumps(payload, ensure_ascii=False) + "\n"
            sock.sendall(message.encode("utf-8"))

            with sock.makefile("r", encoding="utf-8") as reader:
                line = reader.readline()
                if not line:
                    raise ConnectionError("Le serveur a fermé la connexion sans répondre (panne possible).")
                return json.loads(line.strip())

    def send_transfer(self, tx_id: str, source: str, destination: str, amount: float) -> dict:
        """Envoie une demande de virement et enregistre la tentative dans l'historique client."""
        payload = {
            "action": "TRANSFER",
            "id": tx_id,
            "source": source,
            "destination": destination,
            "montant": amount,
        }
        try:
            response = self.send_request(payload)
            self._record_history(payload, response.get("status", "UNKNOWN"), response.get("code", ""))
            return response
        except Exception as exc:
            self._record_history(payload, "NO_RESPONSE", str(exc))
            raise

    def get_balance(self, account: str) -> dict:
        return self.send_request({"action": "BALANCE", "account": account})

    def get_accounts(self) -> dict:
        return self.send_request({"action": "ACCOUNTS"})

    def _record_history(self, payload: dict, outcome_status: str, detail: str) -> None:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": time.time(),
            "tx_id": payload["id"],
            "source": payload["source"],
            "destination": payload["destination"],
            "amount": payload["montant"],
            "outcome_status": outcome_status,
            "detail": detail,
        }
        with _history_lock:
            with open(self.history_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_interactive(client: BankClient) -> None:
    """
    Mode interactif en terminal : demande à l'utilisateur de saisir lui-même
    l'identifiant, le compte source, le compte destinataire et le montant,
    puis affiche la demande envoyée et la réponse réelle du serveur.
    """
    print("=" * 62)
    print("   CLIENT BANCAIRE TCP — MODE MANUEL INTERACTIF")
    print("=" * 62)

    while True:
        print("\nQue voulez-vous faire ?")
        print("  1. Effectuer un virement")
        print("  2. Consulter les soldes dans SQLite")
        print("  3. Consulter le solde d'un compte")
        print("  0. Quitter")
        choice = input("Votre choix (0-3) : ").strip()

        if choice == "0":
            print("Fermeture du client.")
            break

        elif choice == "1":
            tx_id = input("Identifiant de transaction (ex: TX-0842) : ").strip()
            source = input("Compte source (ex: A) : ").strip().upper()
            destination = input("Compte destinataire (ex: B) : ").strip().upper()
            amount_str = input("Montant en DT (ex: 250) : ").strip()

            try:
                amount = float(amount_str)
            except ValueError:
                print("[ERREUR] Le montant saisi n'est pas un nombre valide.")
                continue

            demande = {"action": "TRANSFER", "id": tx_id, "source": source,
                       "destination": destination, "montant": amount}
            print("\n[Client] Demande envoyée :", json.dumps(demande, ensure_ascii=False))

            try:
                resp = client.send_transfer(tx_id, source, destination, amount)
                print("[Client] Réponse reçue du serveur :")
                print(json.dumps(resp, indent=2, ensure_ascii=False))
            except Exception as exc:
                print(f"[Client] ERREUR / AUCUNE RÉPONSE DU SERVEUR : {exc}")

        elif choice == "2":
            try:
                resp = client.get_accounts()
                print("[Client] Soldes actuels dans SQLite :")
                print(json.dumps(resp, indent=2, ensure_ascii=False))
            except Exception as exc:
                print(f"[Client] Impossible de joindre le serveur : {exc}")

        elif choice == "3":
            acc = input("Nom du compte (ex: A) : ").strip().upper()
            try:
                resp = client.get_balance(acc)
                print("[Client] Réponse reçue :")
                print(json.dumps(resp, indent=2, ensure_ascii=False))
            except Exception as exc:
                print(f"[Client] Impossible de joindre le serveur : {exc}")

        else:
            print("Choix invalide, veuillez saisir 0, 1, 2 ou 3.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Client TCP Ghost Transaction")
    subparsers = parser.add_subparsers(dest="command", required=False)

    p_tx = subparsers.add_parser("transfer", help="Envoyer un virement")
    p_tx.add_argument("tx_id")
    p_tx.add_argument("source")
    p_tx.add_argument("destination")
    p_tx.add_argument("amount", type=float)

    p_bal = subparsers.add_parser("balance", help="Consulter le solde d'un compte")
    p_bal.add_argument("account")

    subparsers.add_parser("accounts", help="Lister tous les comptes")

    args = parser.parse_args()
    client = BankClient()

    if args.command is None:
        run_interactive(client)
    elif args.command == "transfer":
        resp = client.send_transfer(args.tx_id, args.source, args.destination, args.amount)
        print(json.dumps(resp, indent=2, ensure_ascii=False))
    elif args.command == "balance":
        resp = client.get_balance(args.account)
        print(json.dumps(resp, indent=2, ensure_ascii=False))
    else:
        resp = client.get_accounts()
        print(json.dumps(resp, indent=2, ensure_ascii=False))
