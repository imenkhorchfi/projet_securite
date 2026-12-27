# GHOST TRANSACTION — Secure Banking Transaction System

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Protocol](https://img.shields.io/badge/Protocol-TCP%20%2F%20JSON-0EA5E9)
![Database](https://img.shields.io/badge/Persistence-SQLite%20ACID%20(WAL)-7C3AED)
![Status](https://img.shields.io/badge/Tests-Verified-10B981)

> **Mini-projet universitaire (P3 – Transaction Fantôme)**  
> Système bancaire client-serveur tolérant aux pannes garantissant l'**atomicité**, l'**idempotence** et la **cohérence concurrente** des virements TCP.

---

## Sommaire

1. [Contexte et Problématique](#1-contexte-et-problématique)
2. [Objectifs de Sécurité et Garanties](#2-objectifs-de-sécurité-et-garanties)
3. [Architecture du Système](#3-architecture-du-système)
4. [Structure du Dépôt](#4-structure-du-dépôt)
5. [Installation et Prérequis](#5-installation-et-prérequis)
6. [Guide d'Exécution (Mode Manuel & Interface)](#6-guide-dexécution-mode-manuel--interface)
7. [Scénarios de Validation et Résultats Attendus](#7-scénarios-de-validation-et-résultats-attendus)
8. [Décisions Techniques Clés](#8-décisions-techniques-clés)
9. [Preuves d'Audit et Démonstration](#9-preuves-daudit-et-démonstration)
10. [Déclaration d'Utilisation de l'IA](#10-déclaration-dutilisation-de-lia)

---

## 1. Contexte et Problématique

Lors d'un transfert bancaire sur un réseau TCP (`Compte A : 1250 DT` → `Compte B : 780 DT`, virement `TX-0842` de `250 DT`) :

1. Le client transmet la demande de virement au serveur.
2. Le serveur valide les soldes, débite `A` (`1000 DT`), crédite `B` (`1030 DT`) et persiste l'opération dans SQLite.
3. **Une panne survient avant que la réponse TCP n'atteigne le client** (coupure réseau, arrêt brutal du serveur ou timeout).
4. Sans confirmation, le client réémet exactement la même demande `TX-0842`.

Sans mécanisme de tolérance aux pannes, le serveur exécuterait le débit une seconde fois (**duplication de transaction**). Ce projet résout le problème de la **transaction fantôme** tout en protégeant l'intégrité des soldes en environnement concurrent.

---

## 2. Objectifs de Sécurité et Garanties

| Propriété | Garantie implémentée |
| :--- | :--- |
| **Idempotence stricte** | Un identifiant `tx_id` rejoué avec les mêmes paramètres retourne la réponse sauvegardée (`idempotent_replay: true`) sans aucun nouveau débit. |
| **Détection de conflit** | Toute réutilisation d'un `tx_id` existant avec un montant ou un destinataire différent est bloquée (`REJECTED` / `IDEMPOTENCY_CONFLICT`). |
| **Atomicité & Durabilité** | Les soldes et le journal des transactions sont persistés sur disque via SQLite (`WAL` + `synchronous=FULL`). |
| **Reprise après panne partielle** | Au redémarrage, `recover_partial_transactions()` achève automatiquement toute transaction interrompue après le débit source et avant le crédit destination (`PARTIAL_PENDING`). |
| **Concurrence maîtrisée** | La sérialisation par `threading.Lock()` et `BEGIN IMMEDIATE` empêche deux requêtes parallèles d'exploiter simultanément le même solde. |
| **Audit indépendant** | Un contrôleur externe vérifie l'unicité des débits, l'exactitude des soldes et la conservation de la masse monétaire (`2030.00 DT`). |

---

## 3. Architecture du Système

```text
+-----------------------+       TCP / JSON (\n)       +-----------------------------------+
|  Client TCP           | <-------------------------> |  Serveur TCP Multi-threadé        |
|  client/client.py     |                             |  server/server.py                 |
|  - Mode interactif    |                             |  - Pool de threads clients        |
|  - Historique local   |                             |  - Simulation pannes (--crash-*)  |
+-----------------------+                             +-----------------+-----------------+
            |                                                           |
            | logs/client_history.jsonl                                 v
            |                                         +-----------------------------------+
            |                                         |  Moteur Transactionnel            |
            |                                         |  server/transaction.py            |
            |                                         |  - Verrou threading.Lock()        |
            |                                         |  - Contrôle idempotence           |
            |                                         |  - Reprise au redémarrage         |
            |                                         +-----------------+-----------------+
            |                                                           |
            |                                                           v
            |                                         +-----------------------------------+
            |                                         |  Persistance SQLite ACID          |
            |                                         |  server/database.py -> bank.db    |
            |                                         |  - Table accounts (CHECK >= 0)    |
            |                                         |  - Table transactions (PK tx_id)  |
            |                                         +-----------------+-----------------+
            |                                                           |
            +---------------------------+   +---------------------------+
                                        |   |
                                        v   v
                        +-----------------------------------+
                        |  Contrôleur Indépendant           |
                        |  controller/fault_controller.py   |
                        |  - Unicité des débits             |
                        |  - Recalcul des soldes            |
                        |  - Conservation du total          |
                        +-----------------------------------+
```

---

## 4. Structure du Dépôt

```text
projet_securite/
├── server/
│   ├── __init__.py                     # Package Python 'server'
│   ├── database.py                     # Connexion SQLite (WAL + FULL), schéma et soldes
│   ├── transaction.py                  # Logique métier atomique, idempotence, reprise & logs
│   └── server.py                       # Serveur TCP multi-threadé + options de panne
├── client/
│   └── client.py                       # Client TCP (mode manuel interactif & CLI)
├── controller/
│   └── fault_controller.py             # Contrôleur indépendant d'audit
├── tests/
│   ├── test_duplicate.py               # Tests 1, 2 & 3 : virement, répétition, conflit
│   ├── test_failure.py                 # Test 4 : panne après commit + reprise
│   ├── test_partial_failure.py         # Panne partielle (A débité sans crédit B) + réparation
│   ├── test_concurrency.py             # Test 5 : concurrence simultanée (800 vs 600 DT)
│   └── run_all_audits.py               # Exécution complète & génération de audit_report.md
├── database/
│   └── bank.db                         # Base SQLite persistante (A=1250 DT, B=780 DT)
├── logs/
│   ├── transactions.log                # Journal serveur horodaté
│   └── client_history.jsonl            # Historique des requêtes clientes
├── reports/
│   ├── audit_report.md                 # Fiches d'audit générées après exécution réelle
│   ├── GUIDE_TESTS_MANUELS_VIDEO.md    # Fiches de démonstration manuelle
│   └── demo_ghost_transaction_6min.mp4 # Vidéo de démonstration (6 minutes)
├── ghost_simulator.py                  # Interface visuelle de contrôle manuel (Tkinter)
├── requirements.txt                    # Modules utilisés (bibliothèque standard Python 3)
├── .gitignore
└── README.md
```

---

## 5. Installation et Prérequis

- **Système** : Windows 10/11 (compatible Linux/macOS)
- **Python** : Version **3.10+** (bibliothèque standard uniquement : `socket`, `sqlite3`, `json`, `logging`, `threading`, `tkinter`)

### Clonage et initialisation (PowerShell / VS Code)

```powershell
git clone https://github.com/imenkhorchfi/projet_securite.git
cd projet_securite

# Vérifier la version de Python
python --version

# Initialiser une base SQLite propre (A = 1250.0 DT, B = 780.0 DT)
python server/database.py
```

---

## 6. Guide d'Exécution (Mode Manuel & Interface)

### Option A — Interface visuelle de contrôle manuel
```powershell
python ghost_simulator.py
```
Permet de démarrer/arrêter manuellement le serveur, de saisir vos propres virements (`ID`, `Source`, `Destination`, `Montant`), d'observer le déplacement des paquets sur les flèches, de consulter SQLite et de lancer l'audit du contrôleur.

### Option B — Exécution manuelle en terminaux (VS Code)

1. **Terminal 1 — Démarrer le serveur TCP** :
   ```powershell
   # Mode normal
   python server/server.py

   # Optionnel : simuler une panne après commit sur TX-0842
   python server/server.py --crash-after-commit TX-0842

   # Optionnel : simuler une panne partielle (A débité, B non crédité)
   python server/server.py --crash-partial TX-0842
   ```

2. **Terminal 2 — Lancer le client interactif** :
   ```powershell
   python client/client.py
   ```
   Ou envoyer directement une commande :
   ```powershell
   python client/client.py transfer TX-0842 A B 250
   python client/client.py accounts
   python client/client.py balance A
   ```

3. **Lancer le contrôleur indépendant** :
   ```powershell
   python controller/fault_controller.py
   ```

---

## 7. Scénarios de Validation et Résultats Attendus

Exécution de l'ensemble de la suite de tests automatisés :

```powershell
python tests/test_duplicate.py
python tests/test_failure.py
python tests/test_partial_failure.py
python tests/test_concurrency.py
python tests/run_all_audits.py
```

| Test | Scénario | Résultat attendu |
| :--- | :--- | :--- |
| **Test 1 — Virement normal** | `TX-0842` : `A (1250 DT)` → `B (780 DT)`, `250 DT` | `SUCCESS`, `A = 1000.0 DT`, `B = 1030.0 DT` |
| **Test 2 — Demande répétée** | Renvoi identique de `TX-0842` (`250 DT`) | `SUCCESS`, `idempotent_replay = true`, aucun 2ᵉ débit |
| **Test 3 — Conflit d'identifiant** | Réutilisation de `TX-0842` avec `400 DT` ou destinataire `C` | `REJECTED` (`IDEMPOTENCY_CONFLICT`), soldes intacts |
| **Test 4 — Panne & Reprise** | Arrêt brutal après commit avant réponse TCP, redémarrage, relance | 1er envoi sans réponse, relance `idempotent_replay = true` |
| **Test 4b — Panne partielle** | Arrêt après débit de `A` (`1000 DT`) et avant crédit de `B` (`780 DT`) | Réparation automatique au redémarrage (`B = 1030.0 DT`, total `2030.0 DT`) |
| **Test 5 — Concurrence** | Deux threads simultanés (`800 DT` et `600 DT`) sur `A = 1250 DT` | Un seul `SUCCESS`, le second `REJECTED (INSUFFICIENT_FUNDS)` |

---

## 8. Décisions Techniques Clés

1. **Persistance SQLite (`WAL` + `synchronous=FULL`)**  
   Contrairement au stockage en mémoire vive (perdu lors d'un arrêt brutal), SQLite garantit l'écriture physique sur disque et permet au serveur de retrouver l'état exact des comptes et des transactions après redémarrage.
2. **Atomicité via transaction SQL (`BEGIN IMMEDIATE` + `commit()`)**  
   Le débit du compte source, le crédit du compte destinataire et l'insertion du résultat dans `transactions` forment une unité indivisible.
3. **Clé primaire `tx_id` + empreinte des paramètres**  
   Stocker `tx_id` comme clé primaire avec `(source, destination, amount)` et `result_json` assure à la fois le rejeu idempotent des relances légitimes et le blocage immédiat des réutilisations frauduleuses.
4. **Synchronisation concurrente à deux niveaux**  
   L'association d'un verrou applicatif (`threading.Lock()`) et du verrou exclusif SQLite (`BEGIN IMMEDIATE`) élimine les conditions de course (*race conditions*) lors d'appels simultanés.

---

## 9. Preuves d'Audit et Démonstration

- **Fiches d'audit générées** : [`reports/audit_report.md`](reports/audit_report.md)
- **Guide des tests manuels** : [`reports/GUIDE_TESTS_MANUELS_VIDEO.md`](reports/GUIDE_TESTS_MANUELS_VIDEO.md)
- **Vidéo de démonstration (6 min)** : [`reports/demo_ghost_transaction_6min.mp4`](reports/demo_ghost_transaction_6min.mp4)
- **Journaux d'exécution** : `logs/transactions.log` et `logs/client_history.jsonl`

---

## 10. Déclaration d'Utilisation de l'IA

Conformément aux consignes universitaires, l'architecture modulaire, la rédaction guidée et commentée du code Python, les scripts de tests et la documentation ont été réalisés avec l'assistance d'une intelligence artificielle (Antigravity / Gemini) utilisée comme tuteur pédagogique. L'ensemble des tests, journaux et captures présentés dans ce dépôt provient d'exécutions réelles vérifiées sur la machine.
