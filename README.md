# GHOST TRANSACTION : fiabilité d'une mini-banque TCP

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Protocole](https://img.shields.io/badge/Protocole-TCP%20%2F%20JSON-0EA5E9)
![Base](https://img.shields.io/badge/Persistance-SQLite%20(WAL)-7C3AED)

> Mini-projet universitaire **P3 – Transaction fantôme** : système bancaire client-serveur qui garantit qu'un virement n'est appliqué qu'une fois, malgré les pannes et les relances.

## Sommaire

1. [Sujet](#1-sujet)
2. [Fonctionnalités](#2-fonctionnalités)
3. [Architecture](#3-architecture)
4. [Structure du dépôt](#4-structure-du-dépôt)
5. [Installation](#5-installation)
6. [Lancement](#6-lancement)
7. [Points d'arrêt et règle de reprise](#7-points-darrêt-et-règle-de-reprise)
8. [Cas de validation](#8-cas-de-validation)
9. [Tests et journaux](#9-tests-et-journaux)
10. [Décisions techniques](#10-décisions-techniques)
11. [Déclaration d'utilisation de l'IA](#11-déclaration-dutilisation-de-lia)

## 1. Sujet

**Objectif :** prolonger la mini-banque TCP du TP et prouver l'effet d'un virement malgré les pannes et les relances.

Le serveur peut enregistrer un virement puis s'arrêter avant de répondre. Le client, sans réponse, ignore si l'opération a réussi et renvoie la demande. Sans protection, le compte source serait débité deux fois : c'est la **transaction fantôme**.

Chaque demande contient un identifiant (`tx_id`), un compte source, un compte destinataire et un montant.

## 2. Fonctionnalités

| Fonctionnalité | Comportement |
| :--- | :--- |
| Idempotence | Une relance identique rend le résultat enregistré (`idempotent_replay: true`). |
| Détection de conflit | Un `tx_id` réutilisé avec un autre montant ou destinataire est refusé (`IDEMPOTENCY_CONFLICT`). |
| Durabilité | Soldes et transactions sont enregistrés dans SQLite (`WAL`, `synchronous=FULL`). |
| Reprise | Une transaction partielle est achevée au redémarrage. |
| Concurrence | Les virements simultanés ne peuvent pas dépenser le même solde. |
| Audit indépendant | Vérification de l'unicité des débits, des soldes et de la conservation du total. |
| Interface graphique | Contrôle manuel du serveur et du client, avec soldes et journal affichés. |

## 3. Architecture

```text
+------------------+     TCP / JSON (\n)     +---------------------------+
|   Client TCP     | <---------------------> |  Serveur multi-threadé    |
| client/client.py |                         |  server/server.py         |
+--------+---------+                         +-------------+-------------+
         |                                                 |
         |                                                 v
         |                                   +---------------------------+
         |                                   |  Moteur transactionnel    |
         |                                   |  server/transaction.py    |
         |                                   +-------------+-------------+
         |                                                 |
         v                                                 v
  client_history.jsonl                        bank.db  +  transactions.log
         |                                                 |
         +----------------> Contrôleur <-------------------+
                      controller/fault_controller.py
```

**Déroulement d'un virement :** le client envoie la demande, le serveur cherche le `tx_id`, puis rend le résultat existant, refuse un conflit, ou exécute le virement, l'enregistre et répond.

## 4. Structure du dépôt

```text
projet_securite/
├── server/
│   ├── database.py          # Connexion SQLite, schéma, soldes initiaux
│   ├── transaction.py       # Virement, idempotence, reprise
│   └── server.py            # Serveur TCP et simulation de pannes
├── client/client.py         # Client interactif ou en ligne de commande
├── controller/fault_controller.py   # Audit indépendant
├── tests/                   # Scénarios automatisés
├── database/bank.db         # Base persistante
├── logs/                    # Journaux serveur et client
├── ghost_simulator.py       # Interface graphique Tkinter
├── requirements.txt
└── README.md
```

## 5. Installation

**Prérequis :** Python 3.10 ou plus, sous Windows, Linux ou macOS. Seule la bibliothèque standard est utilisée (`socket`, `sqlite3`, `json`, `logging`, `threading`, `tkinter`). Sous Linux, installez `python3-tk` si Tkinter est absent.

```powershell
git clone https://github.com/imenkhorchfi/projet_securite.git
cd projet_securite
python --version
python server/database.py   # A = 1250 DT, B = 780 DT
```

## 6. Lancement

Les commandes s'exécutent depuis la racine du projet.

### Interface graphique

```powershell
python ghost_simulator.py
```

1. Cliquez sur **Démarrer Serveur** (`127.0.0.1:5000`).
2. Saisissez l'identifiant, la source, la destination et le montant.
3. Cliquez sur **Envoyer Virement (TCP)**.
4. Consultez la réponse, le journal et les soldes.
5. Cliquez sur **Audit Contrôleur** pour vérifier le résultat.

**Réinitialiser Base** supprime la base et les journaux : sauvegardez vos preuves avant.

### En terminaux

Ne lancez pas ce serveur en même temps que celui de l'interface.

```powershell
# Terminal 1
python server/server.py

# Terminal 2
python client/client.py                                  # mode interactif
python client/client.py transfer TX_ORION_927 A B 30
python client/client.py accounts
python client/client.py balance A

# Audit
python controller/fault_controller.py
```

## 7. Points d'arrêt et règle de reprise

**Règle :** le client renvoie la même demande avec le même `tx_id`. L'état enregistré en base fait foi, pas la réception d'une réponse.

| Moment de l'arrêt | Déclenchement | État après redémarrage | Effet de la relance |
| :--- | :--- | :--- | :--- |
| Avant l'enregistrement | Arrêt manuel | Aucun effet | Virement traité normalement |
| Après l'enregistrement, avant la réponse | `--crash-after-commit <tx_id>` | Virement appliqué | Résultat enregistré, sans second débit |
| Après le débit, avant le crédit (simulé) | `--crash-partial <tx_id>` | Crédit achevé par `recover_partial_transactions()` | Pas de second débit |

Le mode `--crash-partial` crée volontairement un état `PARTIAL_PENDING` pour tester la reprise. Le fonctionnement normal utilise une seule transaction SQL.

## 8. Cas de validation

Soldes initiaux **A = 100 DT, B = 50 DT** (à régler au préalable), virement de 30 DT de A vers B.

```powershell
# Terminal 1
python server/server.py --crash-after-commit TX_ORION_927
# Terminal 2 : aucune réponse attendue
python client/client.py transfer TX_ORION_927 A B 30
# Terminal 1 : redémarrage
python server/server.py
# Terminal 2 : relance, puis conflit
python client/client.py transfer TX_ORION_927 A B 30
python client/client.py transfer TX_ORION_927 A B 35
python controller/fault_controller.py
```

| Étape | Réponse attendue | A | B | Total |
| :--- | :--- | ---: | ---: | ---: |
| Départ | | 100 | 50 | 150 |
| Après enregistrement | aucune (panne) | 70 | 80 | 150 |
| Relance identique | `SUCCESS`, `idempotent_replay: true` | 70 | 80 | 150 |
| Même `tx_id`, montant 35 | `REJECTED`, `IDEMPOTENCY_CONFLICT` | 70 | 80 | 150 |

**L'absence de réponse ne prouve pas un échec.** La panne survient après l'enregistrement : le virement est effectif avant la relance et reste unique après. La comparaison du journal serveur, de l'historique client et des soldes le démontre.

**Virement concurrent :** pendant la relance, envoyez un autre virement depuis un troisième terminal. Le contrôleur doit rattacher chaque effet à sa demande.

## 9. Tests et journaux

```powershell
python tests/test_duplicate.py         # virement, répétition, conflit
python tests/test_failure.py           # panne après enregistrement
python tests/test_partial_failure.py   # panne partielle
python tests/test_concurrency.py       # 800 et 600 DT sur 1250 DT
```

Pour la concurrence, un seul virement réussit et l'autre est refusé (`INSUFFICIENT_FUNDS`).

| Preuve | Contenu |
| :--- | :--- |
| `logs/transactions.log` | Journal horodaté du serveur |
| `logs/client_history.jsonl` | Historique des demandes du client |
| `controller/fault_controller.py` | Verdict sur les débits, les soldes et le total |

## 10. Décisions techniques

- **SQLite plutôt que la mémoire vive :** l'état survit à l'arrêt du serveur.
- **`tx_id` en clé primaire :** les paramètres et le résultat sont conservés pour rejouer la réponse ou refuser un conflit.
- **Transaction SQL atomique :** débit, crédit et résultat sont validés ensemble.
- **Double verrouillage :** `threading.Lock()` et `BEGIN IMMEDIATE` évitent les conditions de course.

## 11. Déclaration d'utilisation de l'IA

J'ai utilisé **Gemini** comme aide au code et à la documentation, et **Claude** pour la rédaction de ce README. 