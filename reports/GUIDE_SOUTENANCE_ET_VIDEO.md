# Guide de Soutenance : Plan Vidéo & Répartition en Binôme

---

## Partie A : Plan de la Vidéo de Démonstration (3 à 4 minutes)

### 1. Introduction & Problématique (30 sec)
- *À l'écran :* Ouvrir VS Code sur le dossier `ghost-transaction/` et montrer le `README.md`.
- *Script oral :*
  > « Bonjour, nous présentons notre projet **Ghost Transaction**, un système bancaire TCP sécurisé en Python. Le problème qu'il résout est la transaction fantôme : lorsqu'un serveur exécute un virement de 250 DT mais tombe en panne avant d'envoyer sa réponse, le client renvoie la demande. Notre système garantit qu'un virement n'est jamais exécuté deux fois. »

### 2. Architecture Générale (30 sec)
- *À l'écran :* Montrer rapidement `server/database.py`, `server/transaction.py`, `server/server.py`, `client/client.py` et `controller/fault_controller.py`.
- *Script oral :*
  > « L'architecture sépare la persistance SQLite dans `database.py`, la logique atomique et l'idempotence dans `transaction.py`, le serveur TCP multi-threadé dans `server.py`, le client TCP dans `client.py`, et un contrôleur indépendant dans `fault_controller.py`. »

### 3. Démonstration Réelle en Direct (1 min 45)
- *À l'écran :* 2 terminaux dans VS Code (ou `python tests/run_custom_scenario.py --crash after_commit --conflict-amount 400`).
  1. Terminal 1 : `python server/server.py --crash-after-commit TX-0842`
  2. Terminal 2 : `python client/client.py transfer TX-0842 A B 250` → montrer la coupure côté client (`ConnectionError`).
  3. Terminal 1 : `python server/server.py` (redémarrage : affiche `soldes={'A': 1000.0, 'B': 1030.0}`).
  4. Terminal 2 : `python client/client.py transfer TX-0842 A B 250` → montrer `"idempotent_replay": true` et les soldes inchangés (`A=1000.0, B=1030.0`).
  5. Terminal 2 : `python client/client.py transfer TX-0842 A B 400` → montrer `"code": "IDEMPOTENCY_CONFLICT"`.
  6. Terminal 2 : ouvrir `logs/transactions.log` et lancer `python controller/fault_controller.py` → montrer `[VALIDE]`.

### 4. Explication de 2 Décisions Techniques Importantes (45 sec)
- *À l'écran :* Afficher `server/transaction.py` (`BEGIN IMMEDIATE` + `conn.commit()` + `SELECT ... WHERE tx_id = ?`).
- *Script oral :*
  > « Première décision : nous utilisons **SQLite avec `BEGIN IMMEDIATE` et `conn.commit()`** au lieu de variables Python en mémoire, car les variables disparaissent au redémarrage alors que SQLite garantit que le débit de A, le crédit de B et l'enregistrement de `TX-0842` sont validés ensemble sur disque de façon atomique.  
  > Deuxième décision : nous stockons **l'identifiant `tx_id` comme clé primaire avec ses paramètres et sa réponse JSON**, ce qui permet à la fois de renvoyer l'ancien résultat lors d'une relance identique et de bloquer toute réutilisation frauduleuse avec un autre montant. »

---

## Partie B : Répartition Individuelle en Binôme

### Membre 1 : Côté Réseau, Serveur TCP & Tolérance aux Pannes
- **Fichiers présentés** : `server/server.py`, `client/client.py`, `tests/test_failure.py`.
- **Tests démontrés** : Lancement du serveur/client, Test 1 (virement normal) et Test 4 (panne simulée `--crash-after-commit` + redémarrage).
- **Questions possibles du professeur & réponses** :
  1. *« Comment le serveur sait-il où commence et où finit un message JSON sur TCP ? »*
     → TCP est un flux d'octets continu ; nous ajoutons un saut de ligne `\n` à la fin de chaque JSON et utilisons `makefile("r")` pour lire ligne par ligne.
  2. *« Que se passe-t-il si le client renvoie la demande après un crash serveur ? »*
     → Le serveur redémarre, recharge la base `bank.db` intacte sur disque, retrouve `TX-0842` dans la table `transactions` et renvoie la réponse sauvegardée sans refaire le virement.

### Membre 2 : Côté Base de Données, Idempotence, Concurrence & Audit
- **Fichiers présentés** : `server/database.py`, `server/transaction.py`, `controller/fault_controller.py`, `tests/test_duplicate.py`, `tests/test_concurrency.py`.
- **Tests démontrés** : Test 2 (relance identique), Test 3 (conflit `400 DT`), Test 5 (concurrence `800 DT` vs `600 DT`) et rapport du contrôleur.
- **Questions possibles du professeur & réponses** :
  1. *« Pourquoi `threading.Lock()` ET `BEGIN IMMEDIATE` dans SQLite ? »*
     → Pour empêcher deux threads simultanés de lire le même solde `1250 DT` en même temps et d'accepter à tort `800 DT` et `600 DT` (ce qui donnerait un solde négatif).
  2. *« Comment le contrôleur indépendant vérifie-t-il qu'il n'y a pas eu de double débit ? »*
     → Il lit la table `transactions` (où `tx_id` est clé primaire unique), recalcule les soldes depuis `A=1250, B=780`, compare avec la table `accounts` et vérifie que le total reste égal à `2030.0 DT`.
