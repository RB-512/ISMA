## ADDED Requirements

### Requirement: Dépôt d'une suggestion depuis n'importe quel écran
Le système SHALL afficher, pour tout utilisateur connecté, un bouton flottant « Une idée ? » en bas à droite de chaque écran. Le bouton SHALL ouvrir un panneau contenant un champ de texte et un ajout de capture d'écran facultatif. Le système SHALL enregistrer automatiquement l'écran depuis lequel la suggestion est déposée, sans que l'utilisateur ait à le préciser.

#### Scenario: Suggestion déposée à chaud
- **WHEN** un utilisateur connecté clique sur « Une idée ? » depuis l'écran de création d'un BDC, saisit un message et valide
- **THEN** la suggestion est enregistrée avec son auteur, le statut « Nouvelle » et le chemin de l'écran concerné, et une confirmation s'affiche sans quitter la page

#### Scenario: Visiteur non connecté
- **WHEN** une page est consultée sans être authentifié
- **THEN** le bouton flottant n'est pas affiché

### Requirement: Capture d'écran jointe à la suggestion
Le système SHALL permettre de joindre une image à une suggestion, soit par le sélecteur de fichier, soit en collant une capture depuis le presse-papier (Ctrl + V). Le système SHALL refuser les images de plus de 5 Mo.

#### Scenario: Capture collée au presse-papier
- **WHEN** l'utilisateur fait une capture d'écran puis presse Ctrl + V dans le panneau
- **THEN** l'image est jointe à la suggestion et un aperçu s'affiche avant l'envoi

#### Scenario: Image trop lourde
- **WHEN** une image de plus de 5 Mo est jointe
- **THEN** le formulaire est refusé avec le message « La capture est trop lourde (5 Mo maximum). »

### Requirement: Suivi des suggestions par l'équipe
Le système SHALL présenter à tout utilisateur connecté la liste de toutes les suggestions de l'équipe, filtrable par statut (Nouvelle, En cours, Faite, Abandonnée). Seul un membre du groupe CDT SHALL pouvoir modifier le statut d'une suggestion et y inscrire la suite donnée.

#### Scenario: La secrétaire consulte sans modifier
- **WHEN** une utilisatrice du groupe Secretaire ouvre la liste des suggestions
- **THEN** elle voit toutes les suggestions et leur avancement, sans contrôle de modification

#### Scenario: Le chef de travaux fait avancer une suggestion
- **WHEN** un membre du groupe CDT choisit le statut « En cours » et enregistre
- **THEN** le statut est mis à jour et la carte est rafraîchie sans rechargement de page

### Requirement: Export des suggestions pour le développement
Le système SHALL produire, à la demande, une archive ZIP contenant un fichier `suggestions.md` et les captures jointes. Le fichier Markdown SHALL indiquer pour chaque suggestion son numéro, son statut, sa date, son auteur, l'écran concerné et son message. L'export SHALL respecter le filtre de statut actif.

#### Scenario: Export complet
- **WHEN** l'utilisateur clique sur « Exporter pour le dev » sans filtre actif
- **THEN** une archive ZIP est téléchargée, contenant `suggestions.md` et un dossier `captures/`

#### Scenario: Export filtré
- **WHEN** le filtre « Faite » est actif au moment de l'export
- **THEN** seules les suggestions au statut « Faite » figurent dans l'archive
