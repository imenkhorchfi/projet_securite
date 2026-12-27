# GHOST TRANSACTION — Secure Banking Transaction System (P3)

> **Mini-projet universitaire** : Fiabilité et tolérance aux pannes d'une mini-banque TCP  
> **Sujet** : **P3 – Transaction fantôme** (empêcher la duplication d'un virement après une panne serveur ou une relance client)

---

## 1. Sujet et Objectifs de sécurité

Lorsqu'un client demande un virement `TX-0842` de `250 DT` de `A` (`1250 DT`) vers `B` (`780 DT`), le serveur peut enregistrer le virement dans SQLite puis **tomber en panne avant d'envoyer sa réponse TCP**. Si le client renvoie la même demande, le système doit :
- **Idempotence** : reconnaître `TX-0842` et renvoyer le résultat déjà enregistré sans refaire le virement.
- **Protection contre les conflits** : refuser `TX-0842` s'il est réutilisé avec un montant ou un destinataire différent (`IDEMPOTENCY_CONFLICT`).
- **Atomicité & Persistance** : enregistrer le débit, le crédit et le résultat ensemble dans SQLite (`BEGIN IMMEDIATE` + `commit()`).
- **Concurrence** : protéger les soldes lorsqu'un plusieurs clients envoient des virements en même temps.

---

## 2. Structure du projet

```text
ghost-transaction/
├── server/
│   ├── __init__.py
│   ├── database.py                 # Connexion SQLite (WAL + FULL sync), tables et soldes
│   ├── transaction.py              # Logique atomique, idempotence, verrou et logging
│   └── server.py                   # Serveur TCP multi-threadé + --crash-after-commit
├── client/
│   └── client.py                   # Client TCP interactif (saisie manuelle) et mode commande
├── controller/
│   └── fault_controller.py         # Contrôleur indépendant d'audit (unicité, soldes, total)
├── database/
│   └── bank.db                     # Base SQLite persistante (A=1250 DT, B=780 DT)
├── logs/
│   ├── transactions.log            # Journal horodaté du serveur
│   └── client_history.jsonl        # Historique des requêtes du client
├── reports/
│   ├── GUIDE_TESTS_MANUELS_VIDEO.md# Fiches et phrases orales pour les 5 tests manuels
│   └── audit_report.md             # Rapports d'audit
├── requirements.txt
└── README.md
```

---

## 3. Installation et Initialisation (Windows / VS Code)

1. Ouvrir le dossier `ghost-transaction` dans **VS Code**.
2. Vérifier Python 3 dans le terminal PowerShell :
   ```powershell
   python --version
   ```
   *(Aucune bibliothèque externe n'est requise : le projet utilise uniquement la bibliothèque standard Python.)*
3. Pour repartir d'une base neuve (`A = 1250.0 DT`, `B = 780.0 DT`) avant de commencer les tests manuels :
   ```powershell
   Remove-Item database\bank.db*, logs\client_history.jsonl, logs\transactions.log -ErrorAction SilentlyContinue
   python server/database.py
   ```

---

## 4. Comment réaliser tous les tests MANUELLEMENT (VS Code)

Vous aurez besoin de **2 terminaux PowerShell** dans VS Code (ou **3 terminaux** pour le Test 5 de concurrence).

### Préparation (Terminaux 1 et 2)
- **Terminal 1 (Serveur)** — démarrez le serveur :
  ```powershell
  python server/server.py
  ```
- **Terminal 2 (Client interactif)** — démarrez le client qui vous demandera l'ID, la source, la destination et le montant :
  ```powershell
  python client/client.py
  ```

---

### TEST 1 : Virement normal
1. Dans le **Terminal 2** (client interactif), choisissez **`1`** (*Effectuer un virement*).
2. Saisissez manuellement :
   - Identifiant : `TX-0842`
   - Source : `A`
   - Destinataire : `B`
   - Montant : `250`
3. **Résultat observé** : Le serveur affiche `Exécution et enregistrement SQLite validés (COMMIT)` ; le client affiche `status: "SUCCESS"`, `idempotent_replay: false`, `A: 1000.0`, `B: 1030.0`.
4. Choisissez **`2`** dans le client pour vérifier les soldes dans SQLite (`A = 1000.0`, `B = 1030.0`).

---

### TEST 2 : Doublon (Demande répétée)
1. Sans redémarrer, choisissez à nouveau **`1`** dans le **Terminal 2**.
2. Saisissez **exactement les mêmes valeurs** : `TX-0842`, `A`, `B`, `250`.
3. **Résultat observé** : Le serveur affiche `Doublon détecté pour TX-0842 — retour du résultat sauvegardé sans second débit` ; le client reçoit `idempotent_replay: true` et les soldes restent `A: 1000.0`, `B: 1030.0`.

---

### TEST 3 : Réutilisation incorrecte d'un identifiant
1. Choisissez **`1`** dans le **Terminal 2**.
2. Saisissez le **même identifiant `TX-0842`**, mais avec un **montant différent** (`400`) : `TX-0842`, `A`, `B`, `400`.
3. **Résultat observé** : Le serveur affiche `Conflit d'idempotence sur TX-0842` ; le client reçoit `status: "REJECTED"`, `code: "IDEMPOTENCY_CONFLICT"`. Les soldes restent inchangés.

---

### TEST 4 : Panne du serveur après sauvegarde, avant réponse
1. Arrêtez le serveur dans le **Terminal 1** avec **`Ctrl + C`**.
2. Réinitialisez la base pour un test propre :
   ```powershell
   Remove-Item database\bank.db*, logs\client_history.jsonl -ErrorAction SilentlyContinue
   ```
3. Démarrez le serveur dans le **Terminal 1** en activant le point d'arrêt simulé juste après le `COMMIT` SQLite et avant la réponse TCP :
   ```powershell
   python server/server.py --crash-after-commit TX-0842
   ```
4. Dans le **Terminal 2** (client), envoyez le virement `TX-0842`, `A`, `B`, `250`.
   - **Observez** : Le serveur affiche `COMMIT` puis `PANNE SIMULÉE` et s'arrête. Le client affiche `ERREUR / AUCUNE RÉPONSE DU SERVEUR`.
5. Redémarrez normalement le serveur dans le **Terminal 1** :
   ```powershell
   python server/server.py
   ```
   - **Observez** : Il affiche `soldes={'A': 1000.0, 'B': 1030.0}` (récupéré depuis SQLite).
6. Dans le **Terminal 2**, renvoyez exactement `TX-0842`, `A`, `B`, `250`.
   - **Observez** : Le client reçoit `status: "SUCCESS"`, `idempotent_replay: true`, `A: 1000.0`, `B: 1030.0` (aucun second débit).

---

### TEST 5 : Concurrence (2 clients simultanés)
1. Réinitialisez la base et laissez le serveur tourner dans le **Terminal 1** (`python server/server.py`).
2. Ouvrez **Terminal 2** et **Terminal 3**. Préparez ces deux commandes et lancez-les en même temps (en appuyant sur Entrée dans les deux terminaux) :
   - **Terminal 2** :
     ```powershell
     python client/client.py transfer TX-CONC-1 A B 800
     ```
   - **Terminal 3** :
     ```powershell
     python client/client.py transfer TX-CONC-2 A B 600
     ```
3. **Résultat observé** : Un seul des deux virements est accepté (`SUCCESS`), l'autre est refusé (`INSUFFICIENT_FUNDS`). Le solde de `A` reste positif (`>= 0`) et le total `A + B` reste égal à `2030.0 DT`.

---

### Vérification finale par le Contrôleur Indépendant
Dans le **Terminal 2**, exécutez :
```powershell
python controller/fault_controller.py
```
Il doit afficher **`VERDICT : [VALIDE] Unicité des débits, soldes et conservation du total OK.`**

---

## 5. Déclaration d'utilisation de l'IA
Conformément aux consignes universitaires, nous déclarons avoir utilisé une intelligence artificielle (Antigravity / Gemini) comme tuteur pédagogique pour structurer l'architecture, rédiger et commenter le code Python et préparer la documentation. Tous les tests manuels et vérifications sont exécutés réellement dans le terminal.
