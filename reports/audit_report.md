# Fiches d'Audit des Tests — GHOST TRANSACTION

Généré automatiquement après exécution réelle le `2026-12-27 12:48:49`.

## TEST 1 : Virement normal
- **Objectif** : Vérifier qu'un virement valide débite A et crédite B correctement.
- **Entrée exacte** : `{"action": "TRANSFER", "id": "TX-0842", "source": "A", "destination": "B", "montant": 250}`
- **Résultat attendu** : status=SUCCESS, A=1000.0 DT, B=1030.0 DT
- **Soldes avant** : `{'A': 1250.0, 'B': 780.0}`
- **Soldes après** : `{'A': 1000.0, 'B': 1030.0}`
- **Résultat réellement obtenu** :
```json
{"tx_id": "TX-0842", "status": "SUCCESS", "code": "OK", "idempotent_replay": false, "balances": {"A": 1000.0, "B": 1030.0}, "message": "Virement de 250.0 DT de A vers B effectué."}
```
- **Traces produites (`logs/transactions.log`)** :
```text
[12:48:45] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1250.0, 'B': 780.0})
[12:48:45] [INFO] Demande TX-0842 reçue (A -> B, 250.00 DT)
[12:48:45] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:45] [INFO] Exécution et enregistrement SQLite validés (COMMIT) pour TX-0842 (250.00 DT). Soldes={'A': 1000.0, 'B': 1030.0}
```
- **Conclusion** : **RÉUSSI**

## TEST 2 : Demande répétée (Idempotence)
- **Objectif** : Vérifier qu'un deuxième envoi identique ne provoque aucun second débit.
- **Entrée exacte** : `{"action": "TRANSFER", "id": "TX-0842", "source": "A", "destination": "B", "montant": 250}`
- **Résultat attendu** : status=SUCCESS, idempotent_replay=true, soldes inchangés (A=1000.0, B=1030.0)
- **Soldes avant** : `{'A': 1000.0, 'B': 1030.0}`
- **Soldes après** : `{'A': 1000.0, 'B': 1030.0}`
- **Résultat réellement obtenu** :
```json
{"tx_id": "TX-0842", "status": "SUCCESS", "code": "OK", "idempotent_replay": true, "balances": {"A": 1000.0, "B": 1030.0}, "message": "Virement de 250.0 DT de A vers B effectué."}
```
- **Traces produites (`logs/transactions.log`)** :
```text
[12:48:46] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1000.0, 'B': 1030.0})
[12:48:46] [INFO] Demande TX-0842 reçue (A -> B, 250.00 DT)
[12:48:46] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:46] [INFO] Doublon détecté pour TX-0842 (paramètres identiques) — retour du résultat sauvegardé sans second débit.
```
- **Conclusion** : **RÉUSSI**

## TEST 3 & CAS INÉDIT : Réutilisation de TX-0842 avec 400 DT (et destinataire C)
- **Objectif** : Vérifier que réutiliser TX-0842 avec un montant ou destinataire différent est refusé.
- **Entrée exacte** : `1) TX-0842 (A->B, 400 DT)  |  2) TX-0842 (A->C, 250 DT)`
- **Résultat attendu** : status=REJECTED, code=IDEMPOTENCY_CONFLICT, soldes inchangés (A=1000.0, B=1030.0)
- **Soldes avant** : `{'A': 1000.0, 'B': 1030.0}`
- **Soldes après** : `{'A': 1000.0, 'B': 1030.0}`
- **Résultat réellement obtenu** :
```json
1) {"tx_id": "TX-0842", "status": "REJECTED", "code": "IDEMPOTENCY_CONFLICT", "idempotent_replay": false, "balances": {"A": 1000.0, "B": 1030.0}, "message": "Identifiant TX-0842 déjà utilisé avec des paramètres différents (A -> B, 250.0 DT)."}
2) {"tx_id": "TX-0842", "status": "REJECTED", "code": "IDEMPOTENCY_CONFLICT", "idempotent_replay": false, "balances": {"A": 1000.0, "B": 1030.0}, "message": "Identifiant TX-0842 déjà utilisé avec des paramètres différents (A -> B, 250.0 DT)."}
```
- **Traces produites (`logs/transactions.log`)** :
```text
[12:48:46] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1000.0, 'B': 1030.0})
[12:48:47] [INFO] Demande TX-0842 reçue (A -> B, 400.00 DT)
[12:48:47] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:47] [WARNING] Conflit d'idempotence sur TX-0842 : déjà utilisé avec (A -> B, 250.00 DT).
[12:48:47] [INFO] Demande TX-0842 reçue (A -> C, 250.00 DT)
[12:48:47] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:47] [WARNING] Conflit d'idempotence sur TX-0842 : déjà utilisé avec (A -> B, 250.00 DT).
```
- **Conclusion** : **RÉUSSI**

## TEST 4 : Panne serveur avant réponse + redémarrage
- **Objectif** : Simuler un crash après commit SQLite et vérifier la récupération sans double débit.
- **Entrée exacte** : `TX-0842 (A->B, 250 DT) avec --crash-after-commit TX-0842, puis relance après redémarrage`
- **Résultat attendu** : 1er envoi sans réponse (crash), relance retourne SUCCESS + idempotent_replay=true, A=1000.0, B=1030.0
- **Soldes avant** : `{'A': 1250.0, 'B': 780.0}`
- **Soldes après** : `{'A': 1000.0, 'B': 1030.0}`
- **Résultat réellement obtenu** :
```json
1er envoi: [WinError 10054] Une connexion existante a dû être fermée par l’hôte distant
Relance: {"tx_id": "TX-0842", "status": "SUCCESS", "code": "OK", "idempotent_replay": true, "balances": {"A": 1000.0, "B": 1030.0}, "message": "Virement de 250.0 DT de A vers B effectué."}
Audit valid=True
```
- **Traces produites (`logs/transactions.log`)** :
```text
[12:48:47] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1250.0, 'B': 780.0})
[12:48:47] [WARNING] Mode simulation de panne activé sur tx_id=TX-0842
[12:48:48] [INFO] Demande TX-0842 reçue (A -> B, 250.00 DT)
[12:48:48] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:48] [INFO] Exécution et enregistrement SQLite validés (COMMIT) pour TX-0842 (250.00 DT). Soldes={'A': 1000.0, 'B': 1030.0}
[12:48:48] [CRITICAL] PANNE SIMULÉE après commit de TX-0842 (avant envoi de la réponse TCP) !
[12:48:48] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1000.0, 'B': 1030.0})
[12:48:48] [INFO] Demande TX-0842 reçue (A -> B, 250.00 DT)
[12:48:48] [INFO] Vérification de l'identifiant TX-0842 dans SQLite...
[12:48:48] [INFO] Doublon détecté pour TX-0842 (paramètres identiques) — retour du résultat sauvegardé sans second débit.
```
- **Conclusion** : **RÉUSSI**

## TEST 5 : Concurrence (800 DT et 600 DT simultanés sur A=1250 DT)
- **Objectif** : Vérifier qu'un seul virement passe et qu'aucun solde négatif n'est possible.
- **Entrée exacte** : `2 threads simultanés : TX-RACE-1 (800 DT) et TX-RACE-2 (600 DT)`
- **Résultat attendu** : Un SUCCESS et un REJECTED (INSUFFICIENT_FUNDS), total conservé = 2030.0 DT
- **Soldes avant** : `{'A': 1250.0, 'B': 780.0}`
- **Soldes après** : `{'A': 450.0, 'B': 1580.0}`
- **Résultat réellement obtenu** :
```json
{"TX-RACE-1": {"tx_id": "TX-RACE-1", "status": "SUCCESS", "code": "OK", "idempotent_replay": false, "balances": {"A": 450.0, "B": 1580.0}, "message": "Virement de 800.0 DT de A vers B effectué."}, "TX-RACE-2": {"tx_id": "TX-RACE-2", "status": "REJECTED", "code": "INSUFFICIENT_FUNDS", "idempotent_replay": false, "balances": {"A": 450.0, "B": 1580.0}, "message": "Solde insuffisant sur A (disponible=450.0, demandé=600.0)."}}
```
- **Traces produites (`logs/transactions.log`)** :
```text
[12:48:49] [INFO] Serveur démarré sur 127.0.0.1:5000 (soldes={'A': 1250.0, 'B': 780.0})
[12:48:49] [INFO] Demande TX-RACE-1 reçue (A -> B, 800.00 DT)
[12:48:49] [INFO] Vérification de l'identifiant TX-RACE-1 dans SQLite...
[12:48:49] [INFO] Exécution et enregistrement SQLite validés (COMMIT) pour TX-RACE-1 (800.00 DT). Soldes={'A': 450.0, 'B': 1580.0}
[12:48:49] [INFO] Demande TX-RACE-2 reçue (A -> B, 600.00 DT)
[12:48:49] [INFO] Vérification de l'identifiant TX-RACE-2 dans SQLite...
[12:48:49] [WARNING] Virement TX-RACE-2 refusé (INSUFFICIENT_FUNDS) : Solde insuffisant sur A (disponible=450.0, demandé=600.0).
```
- **Conclusion** : **RÉUSSI**
