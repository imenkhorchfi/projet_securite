# Fiches de Démonstration Manuelle pour la Vidéo — GHOST TRANSACTION

Ce guide est conçu pour présenter **vos propres manipulations en direct** dans les terminaux de VS Code, comme une développeuse qui vérifie elle-même son système.

---

## Rappel avant de commencer l'enregistrement
Ouvrez **2 terminaux PowerShell** côte à côte dans VS Code (un pour le **Serveur** à gauche, un pour le **Client** à droite).  
Réinitialisez la base avant de démarrer :
```powershell
Remove-Item database\bank.db*, logs\client_history.jsonl, logs\transactions.log -ErrorAction SilentlyContinue
python server/database.py
```
Démarrez le serveur dans le **Terminal 1** :
```powershell
python server/server.py
```
Démarrez le client interactif dans le **Terminal 2** :
```powershell
python client/client.py
```

---

## TEST 1 : Virement normal
- **Ce que je vais tester** : Un premier virement valide de `250 DT` du compte `A` (`1250 DT`) vers le compte `B` (`780 DT`) avec l'identifiant `TX-0842`.
- **Pourquoi je réalise ce test** : Pour vérifier que le système de base (communication TCP, validation des soldes, débit/crédit et sauvegarde SQLite) fonctionne correctement.
- **Résultat attendu (à annoncer AVANT le test)** : *« Avant de lancer, je m'attends à ce que le virement soit accepté (`SUCCESS`), que le compte A passe à 1000 DT et le compte B à 1030 DT. »*
- **Manipulation dans le Terminal 2 (Client)** : Choisir `1`, puis saisir `TX-0842`, `A`, `B`, `250`. Puis choisir `2` pour consulter SQLite.
- **Ce que je dois observer** :
  - *Terminal Serveur* : `Demande TX-0842 reçue`, `Vérification de l'identifiant TX-0842`, `Exécution et enregistrement SQLite validés (COMMIT)`.
  - *Terminal Client* : `"status": "SUCCESS"`, `"idempotent_replay": false`, `"A": 1000.0, "B": 1030.0`.
- **Phrase simple pour la vidéo** :
  > « Je commence par lancer mon serveur TCP et mon client interactif. Je saisis un premier virement TX-0842 de 250 DT de A vers B. Comme prévu, le serveur enregistre l'opération dans SQLite et les soldes passent exactement à 1000 DT et 1030 DT. »

---

## TEST 2 : Doublon (Demande répétée à l'identique)
- **Ce que je vais tester** : L'envoi manuel d'une deuxième demande avec **le même identifiant `TX-0842`** et **les mêmes paramètres** (`A`, `B`, `250`).
- **Pourquoi je réalise ce test** : Pour vérifier l'idempotence du système et prouver qu'une répétition réseau ne retire pas deux fois l'argent.
- **Résultat attendu (à annoncer AVANT le test)** : *« Je m'attends à ce que le serveur détecte le doublon, renvoie l'ancien résultat avec `idempotent_replay: true`, et que les soldes restent à 1000 DT et 1030 DT. »*
- **Manipulation dans le Terminal 2 (Client)** : Choisir `1`, puis saisir à nouveau `TX-0842`, `A`, `B`, `250`.
- **Ce que je dois observer** :
  - *Terminal Serveur* : `Doublon détecté pour TX-0842 (paramètres identiques) — retour du résultat sauvegardé sans second débit.`
  - *Terminal Client* : `"idempotent_replay": true` et `"A": 1000.0, "B": 1030.0`.
- **Phrase simple pour la vidéo** :
  > « Maintenant, je renvoie exactement la même demande TX-0842. On voit dans les traces du serveur que le doublon est détecté dans SQLite : il renvoie le résultat sauvegardé sans faire de deuxième débit. »

---

## TEST 3 : Réutilisation incorrecte d'un identifiant
- **Ce que je vais tester** : La réutilisation de `TX-0842` avec un **montant différent** (`400 DT` au lieu de `250 DT`).
- **Pourquoi je réalise ce test** : Pour prouver qu'on ne peut pas détourner un identifiant déjà validé pour faire passer une autre opération.
- **Résultat attendu (à annoncer AVANT le test)** : *« Comme l'identifiant TX-0842 existe déjà avec 250 DT, je m'attends à ce que le serveur refuse cette nouvelle demande de 400 DT. »*
- **Manipulation dans le Terminal 2 (Client)** : Choisir `1`, puis saisir `TX-0842`, `A`, `B`, `400`.
- **Ce que je dois observer** :
  - *Terminal Serveur* : `Conflit d'idempotence sur TX-0842 : déjà utilisé avec (A -> B, 250.00 DT).`
  - *Terminal Client* : `"status": "REJECTED"`, `"code": "IDEMPOTENCY_CONFLICT"`.
- **Phrase simple pour la vidéo** :
  > « J'essaie maintenant de réutiliser l'identifiant TX-0842 pour un montant de 400 DT. Le serveur compare avec ce qui est stocké en base et refuse immédiatement la demande pour conflit d'idempotence. »

---

## TEST 4 : Panne du serveur (Transaction Fantôme)
- **Ce que je vais tester** : Une panne brutale du serveur juste après l'enregistrement SQLite et **avant** l'envoi de la réponse TCP, suivie d'un redémarrage et d'une relance client.
- **Pourquoi je réalise ce test** : C'est le cœur du sujet : vérifier qu'une transaction déjà enregistrée survit à un crash et n'est pas exécutée une deuxième fois lors de la relance.
- **Résultat attendu (à annoncer AVANT le test)** : *« Au premier envoi, le client ne recevra aucune réponse car le serveur va tomber. Après redémarrage, je vais renvoyer TX-0842 et le serveur doit me rendre le résultat sauvegardé sans refaire le virement (A=1000, B=1030). »*
- **Manipulation** :
  1. Terminal 1 : `Ctrl + C` puis réinitialiser `bank.db`, et lancer `python server/server.py --crash-after-commit TX-0842`.
  2. Terminal 2 : envoyer `TX-0842`, `A`, `B`, `250`.
  3. Terminal 1 : redémarrer `python server/server.py`.
  4. Terminal 2 : renvoyer `TX-0842`, `A`, `B`, `250`.
- **Ce que je dois observer** :
  - *Au crash* : le client affiche `ERREUR / AUCUNE RÉPONSE DU SERVEUR`.
  - *Au redémarrage* : le serveur affiche `soldes={'A': 1000.0, 'B': 1030.0}` ; la relance retourne `"idempotent_replay": true`.
- **Phrase simple pour la vidéo** :
  > « Ici, j'ai simulé une panne brutale juste après le commit SQLite mais avant la réponse réseau. Le client n'a rien reçu. Je redémarre le serveur : on voit qu'il a conservé les soldes dans bank.db. Quand je relance TX-0842, il me rend l'ancien résultat sans retirer une seconde fois les 250 DT. »

---

## TEST 5 : Concurrence simultanée & Audit final
- **Ce que je vais tester** : Deux demandes simultanées depuis deux terminaux différents (`800 DT` et `600 DT`) sur le compte `A` (`1250 DT` ou `1000 DT`), puis l'audit par le contrôleur indépendant.
- **Pourquoi je réalise ce test** : Pour vérifier qu'aucune condition de concurrence ne permet à deux virements de passer en même temps et de rendre le solde négatif.
- **Résultat attendu (à annoncer AVANT le test)** : *« Un seul des deux virements doit être accepté, l'autre doit être refusé pour solde insuffisant, et le contrôleur doit valider que le total d'argent est conservé. »*
- **Manipulation** :
  - Lancer dans 2 terminaux en même temps : `python client/client.py transfer TX-CONC-1 A B 800` et `python client/client.py transfer TX-CONC-2 A B 600`.
  - Puis lancer `python controller/fault_controller.py`.
- **Ce que je dois observer** : Un `SUCCESS`, un `REJECTED (INSUFFICIENT_FUNDS)`, et le contrôleur affiche `VERDICT : [VALIDE]`.
- **Phrase simple pour la vidéo** :
  > « Enfin, je lance deux clients en parallèle qui demandent 800 et 600 DT en même temps. Grâce au verrou et à la transaction SQLite BEGIN IMMEDIATE, un seul passe et l'autre est refusé. Le contrôleur indépendant confirme que les soldes et le total de la banque sont parfaitement cohérents. »
