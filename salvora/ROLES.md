# Rôles et accès — SALVORA HRMS

Ce document décrit les droits **après alignement** de l’interface et de l’API. Le backend reste le juge : l’interface masque seulement les actions qui seraient refusées.

Un utilisateur **staff** (RH / paie / admin) qui a aussi une **fiche employé** voit en plus l’espace personnel (`/me`).

## Matrice

| Rôle | Accueil | RH (employés, services, contrats, congés, présences, tableau de bord) | Paie | Comptes | Espace `/me` |
|---|---|---|---|---|---|
| `super_admin` | `/hr` | lecture + écriture, toutes les entreprises | lecture + écriture | oui | seulement si fiche employé |
| `company_admin` | `/hr` | lecture + écriture, **son** entreprise | lecture + écriture | RH et paie de son entreprise | si fiche employé |
| `hr_manager` | `/hr` | lecture + écriture | **lecture seule** | non | si fiche employé |
| `payroll_manager` | `/hr` | **lecture seule** | lecture + écriture | non | si fiche employé |
| `employee` | `/me` | non | non | non | oui (fiche obligatoire) |
| `manager` | `/unassigned` | pas de parcours | — | — | — |

## Détail par rôle

### Superadministrateur (`super_admin`)
Administrateur de la plateforme. Accède à toutes les entreprises.

- Gère les données RH et la paie.
- Crée les administrateurs d’entreprise (`company_admin`) et les comptes RH / paie.
- Accède à `/hr/accounts`.
- Espace `/me` uniquement s’il a une fiche employé.

### Administrateur d’entreprise (`company_admin`)
Dirigeant / admin **d’une seule entreprise** (cloisonnement par `company_id`).

- Gère employés, services, contrats, congés, présences et paie de son entreprise.
- Crée les comptes `hr_manager` et `payroll_manager` (pas `super_admin`, pas un autre `company_admin` sauf règles dirigeant).
- Accède à `/hr/accounts`.

### Responsable Capital Humain (`hr_manager`)
Pilotage du personnel.

- Crée et modifie les fiches, contrats, congés, présences, services.
- Consulte la paie (bulletins) **sans** générer, valider, ni modifier primes / avances.
- N’accède pas à la gestion des comptes.
- Peut attribuer le rôle **employé** sur une fiche, pas les rôles admin / RH / paie.

### Responsable Paie et Conformité (`payroll_manager`)
Préparation et validation des bulletins.

- Consulte les pages RH (nécessaire pour calculer la paie) **sans** bouton de modification.
- Génère, recalcule, saisit primes / avances, valide les bulletins, enregistre la date de paiement.
- N’accède pas à la gestion des comptes.

### Employé (`employee`)
Collaborateur. Le compte utilisateur et la fiche employé utilisent tous deux le code `employee`.

- Accueil : `/me` (profil, congés, pointage, bulletins **validés**).
- L’accès `/me` dépend de la **fiche employé** (`user.employee`), pas seulement du rôle : un RH ou un admin salarié y accède aussi.
- Sans fiche : page **Compte non rattaché** (`/unassigned`), pas de boucle de redirection.

### Responsable de département (`manager`)
Rôle encore présent dans le modèle, **sans parcours applicatif**. Un tel compte atterrit sur `/unassigned`. Il n’est pas proposé dans les formulaires.

## Formulaire « rôle » (fiche employé)

| Connecté en tant que | Rôles qu’il peut attribuer |
|---|---|
| `hr_manager` | employé |
| `company_admin` | employé, `hr_manager`, `payroll_manager` |
| `super_admin` | employé, `hr_manager`, `payroll_manager`, `company_admin` |
| tous | jamais `super_admin` via ce formulaire |

## Comptes (`/hr/accounts`)

- Une seule entrée : `/hr/accounts` (`super_admin` et `company_admin`).
- L’ancienne URL `/portail-personnel` redirige vers `/hr/accounts`.

## Comptes de démo

Mot de passe : `demo1234`

- `hr@demo.cm` — responsable RH  
- `payroll@demo.cm` — responsable paie  
- `employe@demo.cm` — employé  
