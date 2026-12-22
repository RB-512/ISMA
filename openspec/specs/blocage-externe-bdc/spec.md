## ADDED Requirements

### Requirement: Mise en attente d'un bon pour une cause extérieure
Le système SHALL permettre de signaler qu'un bon de commande ne peut pas avancer pour une raison qui ne dépend pas de l'entreprise, au moyen d'un indicateur posé à côté du statut. Le statut du bon ne SHALL PAS être modifié : il répond à « où en est le chantier ? » quand le blocage répond à « est-ce qu'on peut avancer aujourd'hui ? ». La mise en attente SHALL enregistrer un motif parmi une liste courte (locataire injoignable, accès refusé, attente réponse du bailleur, attente devis complémentaire, autre), un commentaire libre facultatif, une date de relance facultative, la date de mise en attente et son auteur. Un bon SHALL pouvoir être mis en attente à n'importe quelle étape du circuit.

#### Scenario: Bon bloqué à l'étape d'attribution
- **WHEN** un bon au statut « À attribuer » est mis en attente avec le motif « Locataire injoignable »
- **THEN** le bon reste au statut « À attribuer », porte l'indicateur « en attente » et l'action est inscrite à son historique

#### Scenario: Un seul blocage à la fois
- **WHEN** une mise en attente est demandée sur un bon déjà en attente
- **THEN** elle est refusée et le blocage en cours reste inchangé

### Requirement: Levée de l'attente en un clic
Le système SHALL permettre de lever l'attente en une action, sans ressaisie. Le bon SHALL reprendre exactement au statut qu'il avait. Le blocage levé SHALL être conservé avec sa date de fin, son auteur de levée et sa durée, afin de pouvoir chiffrer plus tard les jours perdus par bailleur et par motif.

#### Scenario: Reprise du bon
- **WHEN** l'attente d'un bon « À attribuer » bloqué depuis 5 jours est levée
- **THEN** le bon redevient actif au statut « À attribuer », le blocage est clos avec une durée de 5 jours et la reprise est inscrite à l'historique

#### Scenario: Nouveau blocage ultérieur
- **WHEN** un bon dont l'attente a été levée est de nouveau bloqué
- **THEN** un second blocage est enregistré sans effacer le premier

### Requirement: Les bons en attente sortent des listes à traiter
Le système SHALL exclure les bons en attente des compteurs par statut du tableau de bord, de la liste correspondante, des alertes de délai et de l'export de facturation. Ils SHALL être regroupés dans un onglet « En attente » dédié, avec leur nombre. Une recherche par numéro, adresse ou occupant SHALL retrouver un bon même s'il est en attente.

#### Scenario: Compteur « À contrôler » assaini
- **WHEN** un bon « À contrôler » est mis en attente
- **THEN** il disparaît du compteur et de la liste « À contrôler », et apparaît dans l'onglet « En attente »

#### Scenario: Alerte de délai suspendue
- **WHEN** un bon dont le délai est dépassé est mis en attente
- **THEN** il n'est plus signalé parmi les bons en retard, le délai ne dépendant plus de l'entreprise

#### Scenario: Export de facturation
- **WHEN** un export de facturation est préparé alors qu'un bon correspondant aux critères est en attente
- **THEN** ce bon est exclu de l'export et l'écran indique combien de bons en attente ont été écartés

#### Scenario: Recherche d'un bon bloqué
- **WHEN** le numéro d'un bon en attente est saisi dans la recherche
- **THEN** le bon est affiché avec son indicateur d'attente

### Requirement: Lisibilité du blocage
Le système SHALL afficher sur la fiche du bon et dans la liste un indicateur orange portant le motif et le nombre de jours écoulés depuis la mise en attente. La fiche SHALL rappeler le statut auquel le bon reprendra, afficher le commentaire et la date de relance, et signaler qu'une relance est due lorsque cette date est atteinte.

#### Scenario: Relance due
- **WHEN** la date de relance d'un bon en attente est atteinte ou dépassée
- **THEN** la fiche du bon le signale explicitement

### Requirement: Droits de mise en attente
Le système SHALL réserver la mise en attente et sa levée aux groupes Secrétaire et CDT. Les deux actions SHALL être inscrites à l'historique du bon avec leur auteur.

#### Scenario: Utilisateur sans groupe
- **WHEN** un utilisateur authentifié n'appartenant ni au groupe Secrétaire ni au groupe CDT tente de mettre un bon en attente
- **THEN** l'accès est refusé et le bon reste inchangé

### Requirement: Accès à la mise en attente
Le système SHALL proposer la mise en attente depuis la fiche du bon et depuis le panneau latéral du tableau de bord, par un bouton placé dans la rangée d'actions, à tous les statuts sauf « Facturé ». Les deux points d'entrée SHALL ouvrir la même fenêtre de saisie (motif, date de relance, précisions). Après validation depuis le panneau, le système SHALL ramener l'utilisateur sur la liste filtrée qu'il consultait.

#### Scenario: Mise en attente depuis le tableau de bord
- **WHEN** un utilisateur ouvre le panneau latéral d'un bon depuis un onglet filtré et valide la mise en attente
- **THEN** le bon est mis en attente et l'utilisateur revient sur l'onglet filtré, compteurs à jour

#### Scenario: Bon déjà facturé
- **WHEN** le panneau latéral ou la fiche d'un bon au statut « Facturé » est affiché
- **THEN** aucun bouton de mise en attente n'est proposé
