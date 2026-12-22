## ADDED Requirements

### Requirement: PDF d'origine visible pendant la saisie
Le système SHALL afficher le PDF importé à côté du formulaire de création du bon de commande, sans que la secrétaire ait à ouvrir le fichier dans un autre écran. Le PDF SHALL rester visible pendant que le formulaire défile. Il SHALL être affiché que le format ait été reconnu ou non, et SHALL rester affiché lorsque le formulaire est réaffiché après une erreur de saisie.

#### Scenario: PDF reconnu
- **WHEN** un bon de commande d'un bailleur reconnu est importé
- **THEN** l'écran de création affiche le PDF d'origine à côté des champs préremplis, permettant de contrôler l'extraction champ par champ

#### Scenario: PDF non reconnu
- **WHEN** un PDF dont le format n'est pas reconnu est importé
- **THEN** l'écran de création affiche le PDF à côté du formulaire vierge, pour la saisie à la main

#### Scenario: Erreur de saisie
- **WHEN** le formulaire est renvoyé avec un champ obligatoire manquant
- **THEN** le PDF est toujours affiché à côté des champs à corriger

#### Scenario: Écran étroit
- **WHEN** l'écran de création est consulté sur un écran étroit
- **THEN** le PDF est affiché au-dessus du formulaire, et non en deux colonnes

### Requirement: Aucun PDF de bon de commande servi sans authentification
Les PDF des bons de commande contiennent le nom, le téléphone et l'adresse de locataires. Le système SHALL les servir uniquement par une vue Django réservée aux utilisateurs authentifiés, aussi bien le PDF d'un bon enregistré que le fichier en cours d'import. Aucune page SHALL exposer l'URL directe du fichier dans le dossier des médias. La configuration du serveur web SHALL refuser de servir elle-même ces dossiers, afin que la protection ne dépende pas du seul code applicatif.

#### Scenario: Visiteur non connecté
- **WHEN** un visiteur non connecté demande le PDF d'un bon de commande
- **THEN** il est renvoyé vers la page de connexion et n'obtient pas le fichier

#### Scenario: Fichier en cours d'import
- **WHEN** un utilisateur connecté demande le PDF en cours d'import
- **THEN** il reçoit le fichier de sa propre session, et aucun autre : le chemin du fichier n'est jamais accepté depuis l'URL

#### Scenario: PDF absent
- **WHEN** le PDF demandé n'est pas joint au bon ou a disparu du disque
- **THEN** la page d'erreur « introuvable » est renvoyée, sans détail sur le stockage

#### Scenario: Deuxième barrière côté serveur
- **WHEN** une requête vise directement un fichier des dossiers des bons de commande ou des imports en cours dans les médias
- **THEN** le serveur web refuse la requête, même si un lien direct réapparaissait dans une page
