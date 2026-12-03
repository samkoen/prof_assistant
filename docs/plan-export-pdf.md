# Plan — Export PDF d'examen : entête, versions mélangées, scan des QCM

Statut : phases 0 et 1 fusionnées dans `feature/pdf-fidelity` ; phase 2 faite sur `feature/pdf-versions`. Rédigé le 2026-12-03.

## 1. Objectifs

1. Mettre une **entête** configurable sur le PDF d'un examen.
2. Sortir **X PDF différents** du même examen : questions mélangées, et réponses mélangées dans chaque QCM.
3. Plus tard : **scanner les copies** et noter automatiquement les QCM à partir des réponses écrites par l'élève.

Décision prise : les QCM se répondent sur une **grille de réponses à cocher** (feuille de réponses), pas en entourant les lettres dans le corps des questions.

## 2. Existant

| Élément | Où | État |
|---|---|---|
| Génération du PDF | `backend/app/services/exam_pdf.py`, `build_exam_pdf_bytes` (fpdf2) | Page de garde fixe : bandeau bleu, titre, cours, description, durée, lignes nom / ת.ז. |
| Route | `GET /api/exams/{id}/pdf?include_answers=` dans `backend/app/routers/exams.py` | `include_answers` existe côté serveur mais n'est pas proposé dans l'interface |
| Bouton | `downloadExamPdf` dans `frontend/src/api/client.ts`, `useExamManageActions.tsx` | Un clic, aucune option |
| Mélange des questions | `paper_order` dans `exam_sections.py` | Mélange à l'intérieur de chaque partie ; utilisé pour l'examen en ligne |
| Mélange des options | `shuffled_options` dans `option_shuffle.py` | « Toutes les réponses » reste en dernier ; pas de mélange si une option cite des lettres (« א ו-ב ») |
| Notation | `StudentExamAttempt`, `Answer.selected_option_ids`, `scoring.py` | Réutilisable telle quelle pour les copies scannées |
| Dépendances | `fpdf2`, `Pillow`, `pypdf` | Rien pour les QR codes ni l'analyse d'image |

### Écarts constatés à la lecture du code (non testés)

- **Formules et tableaux** : l'écran rend le Markdown, les tableaux et les formules LaTeX (KaTeX). Le PDF ne convertit que `n^2` et `x_{i}` en exposant / indice (`math_markup.py`). Une question avec `$$…$$` ou un tableau sortirait donc en texte brut dans le PDF.
- **Saut de page** : `_write_question` ne vérifie pas la place restante. Une question peut être coupée entre deux pages, et son cadre est alors tracé avec une position de départ de la page précédente.

Ces deux points sont traités en phase 0.

## 3. Phase 0 — Fidélité du contenu

But : ce que l'enseignant voit à l'écran est ce qui sort sur papier.

- Reproduire les deux écarts avec un examen de test (formule `$$…$$`, tableau, question longue en bas de page).
- **Formules et tableaux** : choisir le moteur de rendu (décision D1 ci-dessous).
- **Questions non coupées** : mesurer la hauteur d'une question avant de l'écrire ; si elle ne tient pas, passer à la page suivante. Une question plus haute qu'une page reste coupée, mais sans cadre faux.

Critère de fin : un examen contenant formule, tableau, image et texte hébreu / latin mélangé sort lisible et identique à l'écran, sans question coupée.

### Avancement (2026-12-03, branche `feature/pdf-fidelity`)

Fait :

- **Questions non coupées** : hauteur mesurée sur un PDF jetable à page très haute (pas `offset_rendering`, qui copie tout le PDF à chaque question). Le titre d'une partie reste avec sa première question. Une question plus haute qu'une page reçoit un cadre par page. Même cadre corrigé dans le PDF des matalot (`task_pdf.py`). Coût : 80 questions, 1,4 s → 2,7 s.
- **Sens de l'examen** : les commandes LaTeX (`\frac`, `\sin`) comptaient comme lettres latines ; un examen en hébreu commençant par une formule sortait en mise en page française. Les formules sont maintenant ignorées dans le décompte.
- Tests : `backend/tests/test_exam_pdf_layout.py`.

Constats de la reproduction :

- **Aucune formule ni tableau dans la base locale** : l'essai sur « vrais examens » n'est pas faisable ici. Jeu de formules à construire à partir de la barre de formules et du collage Word (`ommlToLatex.ts`) : fraction, puissance, indice, racine (avec degré), somme, `cases` avec `\text{…}` en hébreu, `aligned`, `matrix`.
- **Hébreu inversé** (non prévu au plan) : `write_html` de fpdf2 reprend le sens de la ligne précédente (`text_shaping["paragraph_direction"]` resté en mémoire). Après une ligne latine, un paragraphe hébreu sort à l'envers ; dans une ligne hébraïque, les îlots latins / chiffres sortent inversés (« PDF » → « FDP », « 90 » → « 09 »). `multi_cell` n'est pas touché. Toute ligne mixte passe aujourd'hui par `write_html` : les PDF actuels sont très probablement touchés.
- `matplotlib` ne sait pas rendre `cases` ni `matrix` : candidat écarté. Reste `ziamath` (pur Python, LaTeX → SVG vectoriel, inséré tel quel par fpdf2).

Conséquence : les formules dans une ligne et le bidi demandent le même travail — un rendu de ligne maison qui remplace `write_html`.

### Rendu du texte (fait)

- **D1 tranchée : `ziamath==0.13`** (pur Python ; version figée car `pdf_math.py` remplace une fonction interne). Essai sur 24 formules (fraction, racine avec degré, somme, intégrale, limite, `cases`, `pmatrix`, `matrix`, `aligned`, vecteur, `binom`…) : toutes rendues, en vecteur, 0,45 s au total. Formule invalide : texte brut imprimé.
- **Hébreu dans `\text{…}`** (modèle `cases` de la barre de formules) : STIX n'a pas l'hébreu ; les glyphes manquants sont pris dans la police du PDF, chargée seulement au premier besoin (~2 s une fois par processus), et posés dans l'ordre visuel comme KaTeX.
- **`app/services/pdf_rich_text.py`** : atomes (caractères, gras `**…**`, exposant / indice hors formule `n^2`, formules), niveaux bidi Unicode (fpdf2) une fois par paragraphe, coupure aux espaces selon la largeur mesurée, ordre visuel (règle L2), dessin par tronçons avec un sens imposé à HarfBuzz. Formules `$…$` dans la ligne, `$$…$$` centrées (même sur plusieurs lignes), tableaux Markdown dessinés avec le même moteur (colonnes de droite à gauche en hébreu, formules possibles dans les cellules).
- Une ligne faite seulement de formules (`$1$`, `$f(x)=2x$`) suit le sens de la question.
- Symboles absents de Segoe UI (✓, ∈) : STIX en police de repli fpdf2. Le « ✓ » du corrigé n'apparaissait pas avant.
- `mixed_bidi_html.py` et `math_markup.py` supprimés (plus utilisés).
- Coût : 80 questions, 2,8 s (1,4 s avant la phase 0).
- Tests : `backend/tests/test_pdf_rich_text.py`, dont un qui échoue si `write_html` est appelé.

### Clôture de la phase 0

- **Blocs de code** ```` ``` ```` et **schémas ASCII** : fond gris, Courier, de gauche à droite, comme l'écran ; une ligne non latine (commentaire en hébreu) prend la police du PDF. Un schéma qui tient sur une page n'est pas coupé.
- **Code dans la ligne** `` `…` `` : Courier, sans les accents graves (vu sur l'examen 41 de la base locale).
- **Arbres ASCII** : une ligne de plusieurs nœuds (« 10   30 ») coupait l'arbre en morceaux, **à l'écran comme dans le PDF** (examen 22). Règle corrigée des deux côtés (`asciiDiagramMarkup.ts`, `pdf_rich_text.py`), tests des deux côtés.
- **Réponses** : gardées entières sur une page (lettre comprise) ; le fond vert d'une bonne réponse a sa hauteur réelle (il débordait sur le pied de page).
- **Question plus haute qu'une page** : commence page suivante s'il reste moins de 40 % de la page.
- **fpdf2** : après un glyphe de la police de repli (✓), la police principale n'était plus resélectionnée (la suite sortait en STIX, sans hébreu) ; corrigé dans `pdf_rich_text.py`.
- **Vérification** : les 35 examens de la base locale (sujet et corrigé, 70 PDF) sortent sans erreur, 1,2 s au plus.

Limites connues :

- Aucune formule ni tableau dans les examens de la base locale : ces deux points ne sont vérifiés que sur des exemples construits.
- Réponse en chiffres seuls dans une question en hébreu (« 0 1 4 ») : calée à droite et lue de gauche à droite, à l'écran (`MixedTextLine`) comme dans le PDF (`line_html_align_dir`).

## 4. Phase 1 — Dialogue d'export et entête

### Dialogue d'export

Le bouton « הורדת PDF » ouvre une fenêtre au lieu de télécharger directement.

| Option | Valeurs | Défaut |
|---|---|---|
| Entête | modèle de l'enseignant, modifiable pour cet examen | modèle par défaut |
| Contenu | sujet élève / sujet avec corrigé | sujet élève |
| Couleur | couleur / noir et blanc | noir et blanc |
| Versions (phase 2) | 1 à 8 | 1 |
| Feuille de réponses (phase 2) | oui / non | oui s'il y a des QCM |

### Champs de l'entête

Tous facultatifs sauf le titre.

- Établissement : nom, logo (image).
- Examen : titre, cours, classe / groupe, date, durée, total des points.
- Enseignant : nom.
- Consignes générales et matériel autorisé (texte libre, plusieurs lignes).
- Zone élève : nom, ת.ז., classe — chaque ligne activable.

### Mise en page

- Page 1 : entête complète.
- Pages suivantes : rappel compact en haut (titre, version) et pied « page x / y ».
- Mode noir et blanc : pas de bandeau plein, traits fins.
- Sens d'écriture : suit `questions_language` de l'examen, comme aujourd'hui.

### Données

- Table `pdf_header_templates` : `id`, `teacher_id`, `institution_name`, `logo_url`, `teacher_name`, `instructions`, `allowed_material`, `student_fields` (JSON), `updated_at`. Un modèle par enseignant.
- Colonne `exams.pdf_header_overrides` (JSONB, nullable) : champs modifiés pour cet examen (date, classe, consignes…).
- Migration Alembic `037_pdf_header`.

### API

- `GET` / `PUT /api/teachers/me/pdf-header` : lire et enregistrer le modèle.
- `POST /api/exams/{id}/pdf` : corps = options du dialogue ; renvoie le PDF. L'ancien `GET` reste pour compatibilité.

### Tests

- Backend : entête complète, entête vide, logo absent, hébreu et français, mode noir et blanc.
- Frontend : dialogue (valeurs par défaut, enregistrement du modèle, téléchargement).

Critère de fin : un enseignant règle son entête une fois, la retrouve sur l'examen suivant, et peut changer la date pour un examen sans toucher au modèle.

### Avancement (2026-12-03, branche `feature/pdf-header`, partie de `feature/pdf-fidelity`)

Fait :

- **Données** : `PdfHeaderTemplate` (`app/models/pdf_header.py`), `exams.pdf_header_overrides`, migration `037_pdf_header` (appliquée sur la base locale).
- **Champs** (`app/schemas/pdf_header.py`) : modèle = établissement, enseignant, consignes, matériel autorisé, lignes élève (nom, ת.ז., classe) ; examen = titre, cours, classe / groupe (repris de `scope_group_name`), date, durée (0 = non imprimée), total des points (affichable ou non), logo affiché ou non. Sans modèle, le nom de l'enseignant est celui du compte.
- **API** (`app/routers/pdf_header.py`) : `GET` / `PUT /api/teachers/me/pdf-header`, `POST` / `DELETE …/logo`, `GET …/logo/{fichier}` (logo rangé sous `question_images_dir/pdf_logos/<id>`), `GET` / `PUT /api/exams/{id}/pdf-header` (`defaults` + `overrides`), `POST /api/exams/{id}/pdf` (corps : `include_answers`, `color`, `header` facultatif). L'ancien `GET …/pdf` reste (entête par défaut, en couleur).
- **Rendu** (`exam_pdf.py`) : logo du côté où commence la ligne, nom de l'établissement à côté ; titre centré (bandeau bleu en couleur, rien en noir et blanc) ; ligne d'infos ; lignes élève sur une ligne ; consignes et matériel dans un cadre fin. Pages 2 et suivantes : titre en rappel en haut. Pied « page x / y » sur toutes les pages (posés à la fin, une fois le nombre de pages connu). Noir et blanc : palette grise (`PALETTE_BW`), bonne réponse du corrigé sur fond gris.
- **Dialogue** (`ExamPdfExportDialog.tsx`, logique dans `utils/pdfExportForm.ts`) : contenu (élève / avec corrigé), impression (noir et blanc par défaut / couleur), champs de l'examen, champs du modèle avec case « enregistrer comme modèle » (cochée par défaut ; décochée, les changements restent sur cet examen). Le logo est enregistré dans le modèle dès l'envoi. Une משימה garde le téléchargement direct (pas d'entête réglable).
- **Tests** : `tests/test_exam_pdf_header.py` (entête complète, vide, durée masquée, logo présent / absent / masqué, hébreu, noir et blanc, corrigé, rappel et pagination), `tests/integration/test_pdf_header.py` (modèle repris sur l'examen suivant, date propre à un examen, export avec entête du dialogue, logo), `pdfExportForm.test.ts`.
- **Vérifié dans le navigateur** (examen 64 de la base locale) : modèle enregistré, date et classe gardées sur cet examen seulement, PDF téléchargé et relu.

Non fait : version (lettre) dans le rappel d'entête, prévue en phase 2.

## 5. Phase 2 — Versions mélangées et feuille de réponses

### Règles de mélange

- Questions : mélange **à l'intérieur de chaque partie** (`paper_order`). L'ordre des parties ne change pas.
- Options : `shuffled_options`, avec ses deux protections existantes.
- Les cases « mélanger les questions » et « mélanger les options » du dialogue reprennent `exam.shuffle_questions` / `exam.shuffle_options` par défaut.
- **Équilibrage** : pour chaque version, plusieurs tirages sont essayés et on garde celui où les bonnes réponses sont le mieux réparties entre les positions.
- Deux versions d'un même tirage ne peuvent pas être identiques.

### Tirage enregistré

Chaque export à plusieurs versions crée un **tirage** conservé en base. C'est ce qui permet de corriger des copies imprimées même si l'examen est modifié ensuite.

- Table `exam_paper_sets` : `id`, `exam_id`, `created_by_id`, `created_at`, `version_count`, `seed`, `header_snapshot` (JSONB), `sheet_layout_version`, `exam_updated_at` (pour signaler que l'examen a changé depuis).
- Table `exam_paper_versions` : `id`, `set_id`, `label` (A, B, C…), `public_code` (court, unique, sans donnée personnelle — c'est ce que contient le QR), `question_order` (JSONB : liste d'identifiants de questions), `option_orders` (JSONB : question → liste d'identifiants d'options), `answer_key` (JSONB : question → options correctes et points, figés au moment du tirage).
- Migration Alembic `038_exam_paper_sets`.

### Sorties

- **Sujets** : un ZIP de X PDF (`<titre>_A.pdf`…), ou un seul PDF regroupé pour l'impression.
- **Corrigés** : par version, une grille compacte (numéro → lettre) et, en option, le sujet complet avec les bonnes réponses surlignées.
- Lettre de version sur chaque page (rappel d'entête et pied de page).

### Feuille de réponses

Dernière page de chaque copie, détachable. Générée dès cette phase même si rien ne la lit encore, pour que les copies imprimées soient scannables en phase 3.

- **Repères** : quatre carrés noirs aux coins, à positions fixes en millimètres.
- **QR code** : `public_code` de la version et numéro de feuille.
- **Zone élève** : nom, ת.ז., classe.
- **Grille** : une ligne par question QCM, numérotée dans l'ordre de la version ; autant de cases que d'options ; lettres hébraïques ou latines selon la langue (règle existante `_option_label`).
- **Réponses multiples** : les lignes des questions à plusieurs bonnes réponses portent une marque « plusieurs réponses possibles ».
- **Consigne imprimée** : comment cocher, comment annuler une case.
- **Capacité** : deux colonnes, environ 40 questions par feuille ; au-delà, une seconde feuille.
- **Géométrie** : calculée uniquement à partir du nombre de questions, du nombre d'options et de `sheet_layout_version`. Le lecteur de la phase 3 recalcule les mêmes positions, sans rien stocker de plus.
- Toujours produite avec fpdf2 (positions exactes), puis ajoutée au sujet avec `pypdf`, quel que soit le moteur choisi en D1.
- Dépendance nouvelle : une bibliothèque de QR code en Python pur (`segno` ou `qrcode`).

### API

- `POST /api/exams/{id}/paper-sets` : crée le tirage (nombre de versions, mélanges, entête, feuille de réponses).
- `GET /api/exams/{id}/paper-sets` : liste des tirages, avec alerte si l'examen a changé depuis.
- `GET /api/paper-sets/{id}/download?kind=students|answer_key&format=zip|merged`.
- Accès réservé à l'enseignant propriétaire et à l'administrateur.

### Tests

- Même `seed` → mêmes versions.
- Chaque version contient exactement les mêmes questions et options que l'examen.
- Mélange limité à la partie ; option épinglée en dernier ; pas de mélange si lettres citées.
- `answer_key` cohérent avec `option_orders`.
- Feuille de réponses : positions des cases identiques entre génération et calcul du lecteur.

Critère de fin : l'enseignant demande 4 versions, reçoit 4 sujets et 4 corrigés, et peut retélécharger le même tirage une semaine plus tard, à l'identique.

### Avancement (2026-12-03, branche `feature/pdf-versions`)

Fait :

- **D2 tranchée : (c)**. La feuille porte nom, ת.ז. et classe à écrire à la main ; les copies personnalisées (b) restent pour plus tard.
- **Données** : `ExamPaperSet` / `ExamPaperVersion` (`app/models/paper_set.py`), migration `038_exam_paper_sets` (appliquée en local). Écart au plan : au lieu de `exam_updated_at` (la date de l'examen ne bouge pas quand on modifie une question), le tirage garde `content_hash`, une empreinte des questions, options, bonnes réponses, points et parties. Il garde aussi `rtl` (sens de la feuille, nécessaire au lecteur) et les options choisies (mélanges, feuille, couleur).
- **Tirage** (`app/services/paper_draw.py`, sans base) : mélange dans chaque partie (`paper_order`), options avec `shuffled_options` (« toutes les réponses » en dernier, rien si lettres citées). Équilibrage : pour chaque question, 6 mélanges essayés et gardé celui qui met la bonne réponse sur la position la moins utilisée ; sur 40 QCM, écart d'au plus 1 entre positions. Versions toutes différentes ; si c'est impossible (trop peu à mélanger), refus 400. Une seule version garde l'ordre de l'enseignant.
- **Feuille de réponses** (`app/services/answer_sheet.py`) : 4 repères noirs de 8 mm aux coins, QR (`segno`, contenu `EX1:<public_code>:<n° de feuille>`), zone élève, consignes (remplir la case ; pour annuler, l'entourer → vérification par l'enseignant), deux colonnes de 22 lignes (44 QCM par feuille, puis une seconde feuille), cases de 5,5 mm, lettre en gris clair dans la case, « * » pour les questions à plusieurs réponses. Numérotation = numéro de la question dans la version (questions ouvertes comptées mais absentes de la grille). En hébreu, tout est en miroir (première colonne et « א » à droite). Géométrie calculée par `layout_sheets(rows, rtl, layout_version)` seulement ; un test vérifie que les rectangles dessinés dans le PDF sont exactement ceux qu'elle renvoie.
- **Sorties** (`app/services/paper_sets.py`) : sujets élève (feuille ajoutée en dernière page avec `pypdf`), sujets avec corrigé (sans feuille), grille de corrigé (une page par version : numéro → lettres, points ; « question ouverte » sinon). PDF regroupé ou ZIP (`<titre>_A.pdf`…). Lettre de version sous le titre, dans le rappel d'entête et dans le pied de page. L'entête est figée dans le tirage.
- **API** (`app/routers/paper_sets.py`, enseignant propriétaire et admin) : `POST` / `GET /api/exams/{id}/paper-sets`, `GET /api/paper-sets/{id}/download?kind=students|teacher|answer_key&format=merged|zip`. `GET /api/exams/{id}/pdf-header` renvoie aussi `shuffle_questions`, `shuffle_options`, `has_qcm` pour les valeurs par défaut du dialogue.
- **Dialogue** : nombre de versions (1 à 8), mélanges (cochés selon l'examen, visibles à partir de 2 versions), feuille de réponses (cochée s'il y a des QCM). Avec plusieurs versions ou une feuille, le téléchargement crée un tirage. Section « הדפסות קודמות » : chaque tirage avec ses boutons (sujets, ZIP, corrigé grille, sujets avec corrigé) et une alerte si l'examen a changé depuis.
- **Tests** : `tests/test_paper_draw.py` (graine, questions et options identiques, partie, option épinglée, lettres citées, équilibrage, corrigé, empreinte, géométrie, positions dessinées), `tests/integration/test_paper_sets.py` (4 versions, ZIP, corrigés, retéléchargement identique, alerte après modification, accès élève refusé), `pdfExportForm.test.ts`.
- **Vérifié dans le navigateur** (examen 64 de la base locale) : 3 versions créées et téléchargées, tirage listé et corrigé retéléchargé ; feuille et sujet relus.

Limites connues :

- Le logo du tirage est celui du modèle au moment du tirage ; s'il est remplacé ensuite, son ancien fichier est effacé et le tirage retéléchargé sort sans logo.
- Les fichiers sont régénérés à chaque téléchargement (environ 1,3 s par version) ; rien n'est mis en cache.
- Une question ajoutée après le tirage est imprimée à la fin (et signalée par l'alerte), sans entrée dans le corrigé figé.

## 6. Phase 3 — Scan et notation automatique

### Parcours

1. L'enseignant choisit le tirage et le groupe (`ExamSession`), puis dépose un PDF de scans ou des photos des feuilles de réponses.
2. Pour chaque feuille : repérage des quatre coins, redressement, lecture du QR, mesure du remplissage de chaque case.
3. Rattachement à un élève du groupe (décision D2).
4. Écran de vérification : les feuilles douteuses sont affichées à côté de leur image, l'enseignant corrige.
5. Validation : création d'un `StudentExamAttempt` et de ses `Answer` (`selected_option_ids` retrouvés via `option_orders`). La note vient du calcul existant, parties « répondre à N sur M » comprises.

### Règles de lecture

- Case cochée, vide ou **douteuse** selon deux seuils de remplissage ; toute case douteuse envoie la feuille en vérification.
- Deux cases cochées sur une question à réponse unique → vérification.
- QR illisible ou repères introuvables → feuille rejetée, à rescanner ou à saisir à la main.
- Gemini (déjà utilisé dans le projet) sert de second avis sur les cases douteuses, jamais de décision finale.

### Données

- `scan_batches` : `id`, `set_id`, `exam_session_id`, `uploaded_by_id`, `status`, `created_at`.
- `scan_sheets` : `id`, `batch_id`, `image_path`, `version_id`, `student_id`, `detected` (JSONB), `status` (ok / à vérifier / rejetée / validée), `attempt_id`.

### Points à régler à ce moment-là

- Dépendances d'analyse d'image (OpenCV, conversion PDF → image) et leur poids sur l'hébergement.
- Copies papier et copie en ligne du même élève pour le même examen : laquelle compte.
- Conservation des images scannées (elles contiennent des noms) : durée et suppression.
- Questions ouvertes : zone « points attribués » sur la feuille de réponses, remplie par l'enseignant, ou saisie dans l'application.

Critère de fin : 30 feuilles scannées d'un coup, notes calculées, et moins d'une feuille sur dix à vérifier à la main.

### Décisions de l'utilisateur (2026-12-03)

- Analyse **dans le navigateur** de l'enseignant : aucun traitement d'image sur le serveur tant que Render reste à 512 Mo.
- Copie papier et copie en ligne du même élève : **la copie papier compte** (la première feuille validée efface les réponses et appréciations en ligne de la tentative).
- Images **conservées**, dans PostgreSQL (table à part `exam_scan_images`, JPEG gris redressé d'environ 100 à 200 Ko), pour pouvoir les déplacer plus tard vers un stockage objet sans toucher au reste. Supprimées avec l'examen ou avec la tentative.
- Questions ouvertes : points **saisis dans l'application** (tableau élève × question).
- Élève (D2 (c)) : choisi par l'enseignant dans la liste du groupe, d'après le nom écrit sur la feuille. Pas de lecture automatique du nom pour l'instant.

### Avancement (2026-12-03, branche `feature/pdf-scan`)

**Fait**

- **Lecteur** (`frontend/src/utils/omr.ts`, `scanSource.ts`) : PDF rendu par pdf.js à 150 dpi ou photo réduite, QR lu par jsQR (il donne la position approximative et le sens de la page, même à l'envers), puis recherche des 4 carrés de coin et homographie mm → pixels. Pour chaque case : part de pixels sombres à l'intérieur (`fill`, bord imprimé exclu) et dans les bandes au-dessus et au-dessous (`ring`, case entourée pour annuler ; les deux bandes doivent être sombres, sinon c'est le cercle d'une ligne voisine). Page redressée en A4 à 5 px/mm, envoyée en JPEG gris.
- **Décision côté serveur** (`app/services/scan_sheets.py`, `read_row`) : cochée ≥ 0,40 ; vide ≤ 0,15 ; entre les deux → `doubtful` ; deux cases sur une question à réponse unique → `several` ; case entourée → `circled` ; lecture absente → `unread`. Les seuils sont au même endroit et testés.
- **Données** (migration `039`) : `exam_scan_sheets` (version, numéro de feuille, élève et groupe choisis, `detected`, `answers` corrigées, `flags`, `fill`, `attempt_id`, `validated_at`) et `exam_scan_images`. Pas de table de lots : une feuille suffit comme unité.
- **API** (`app/routers/scan_sheets.py`, enseignant et administrateur) : `GET /exams/{id}/scan-layout` (positions des cases par version et par feuille, calculées avec `layout_sheets`), `GET /exams/{id}/scan-students`, `GET|POST /exams/{id}/scan-sheets`, `GET /scan-sheets/{id}/image`, `PATCH /scan-sheets/{id}` (réponses, élève), `POST /scan-sheets/{id}/validate`, `DELETE /scan-sheets/{id}`, `GET /exams/{id}/paper-grades`, `PUT /attempts/{id}/paper-open-scores`.
- **Validation** : crée ou reprend la tentative de l'élève dans le groupe, remplace les réponses des questions de la feuille, note avec le calcul existant (`recalculate_attempt_score`). Une même feuille (version, numéro) validée une seconde fois pour l'élève remplace la première. Refusée si des questions restent à vérifier, sans élève, ou si les notes du groupe sont verrouillées. Une correction après validation met la note à jour.
- **Points des questions ouvertes** : enregistrés comme `OpenAnswerEvaluation` (`for_practice = false`, appréciation vide), donc vus par la note et les résultats existants.
- **Écran** `/teacher/exams/:id/scan` (menu de l'examen « סריקת גיליונות תשובות », et lien sous « הדפסות קודמות ») : choix des fichiers, progression, pages non lues avec la raison, liste des feuilles (à vérifier d'abord), « אישור כל המוכנים », revue (image redressée avec les cases lues, clic sur une case ou une lettre pour corriger, « התשובה נכונה » pour confirmer une question signalée, choix de l'élève), onglet des questions ouvertes.
- **Suppression** : feuilles et images supprimées avec l'examen et avec la tentative (élève supprimé, examen retiré d'un groupe) ; feuilles non validées détachées d'un élève ou d'un groupe supprimé.
- **Tests** : `tests/test_scan_reading.py` (7), `tests/integration/test_scan_sheets.py` (3, dont la suppression avec clés étrangères actives) ; `omr.test.ts` (7, pages tournées, à l'envers, case entourée, coin manquant) et `scanReview.test.ts` (6).
- **Vérifié dans le navigateur** sur l'examen local 64 : PDF simulé de deux feuilles remplies, tournées de 1,5° et -1° et décalées ; feuille A lue sans erreur, feuille B signalée exactement sur la case à moitié remplie et la case entourée ; correction, choix de l'élève, validation, 45 points saisis sur la question ouverte → 63 / 78 dans les résultats du groupe. Environ 4 s par page dans le panneau du navigateur.

**Limites connues**

- Pas encore essayé sur de vrais scans ou photos de téléphone : seuils à ajuster sur un premier paquet réel (photo de travers ou ombrée : seuil global d'Otsu, pas de seuil local).
- Un QR illisible rejette la page : pas de saisie manuelle de la version pour l'instant.
- Pas de second avis Gemini sur les cases douteuses ; pas de lecture du nom écrit à la main.
- La lecture se fait page par page dans le fil principal du navigateur (pas de Web Worker) : un paquet de 30 pages prend environ deux minutes.
- Supprimer une feuille validée garde la note de l'élève (choix voulu, rappelé dans l'écran).

## 7. Décisions ouvertes

| # | Question | Options | Recommandation |
|---|---|---|---|
| D1 | Moteur de rendu des formules et tableaux dans le PDF | (a) garder fpdf2 et dessiner formules et tableaux côté serveur ; (b) produire le sujet en HTML avec le même rendu que l'écran, puis le convertir en PDF avec un navigateur sans interface | (a) retenue, faute de mémoire sur l'hébergement actuel — voir « D1 — choix retenu » |
| D2 | Identification de l'élève sur la feuille | (a) grille ת.ז. à cocher ; (b) copies personnalisées, nom et QR par élève ; (c) nom manuscrit lu par Gemini puis confirmé par l'enseignant | **(c) retenue** (phase 2) ; (b) en option plus tard |
| D3 | Sortie par défaut des versions | ZIP de X fichiers / un PDF regroupé | **PDF regroupé** (ZIP disponible) |
| D4 | Nombre maximal de versions | — | **8** |

### D1 — ce que demanderait l'option (b)

L'application tourne sur Render dans une image Docker (`Dockerfile` à la racine, base `python:3.12-slim`). L'option (b) est donc installable : il suffit d'ajouter Chromium à l'image.

Contraintes de l'option (b) :

- **Mémoire** : Chromium consomme quelques centaines de Mo pendant un rendu, dans le même conteneur que l'API. À vérifier contre la mémoire de l'offre Render utilisée.
- **Garde-fous prévus** : un seul rendu PDF à la fois (file d'attente), navigateur lancé à la demande puis fermé, délai maximal par rendu.
- **Image et déploiement** : image plus lourde de plusieurs centaines de Mo, donc construction et déploiement plus longs.
- **Repli** : si le rendu échoue ou dépasse le délai, message d'erreur clair ; l'ancien rendu fpdf2 n'est pas conservé en parallèle.

### D1 — choix retenu

L'instance est en offre Free ; Starter n'apporte pas plus de mémoire (512 Mo dans les deux cas, à confirmer sur le tableau de bord Render). Un dépassement mémoire redémarre tout le conteneur, donc coupe aussi les élèves en train de passer un examen en ligne. L'option (b) n'est donc pas retenue pour l'instant.

**Choix : option (a), rester sur fpdf2.**

- **Tableaux** : rendus par fpdf2, qui sait dessiner des tableaux.
- **Formules** : converties côté serveur en image vectorielle par une bibliothèque Python légère, puis insérées dans le PDF. Bibliothèque à choisir pendant l'essai (candidates : `ziamath`, `matplotlib`).
- **Limite connue** : le tracé des formules ne sera pas identique au pixel près à celui de l'écran, et une formule au milieu d'une ligne en hébreu est le cas le plus délicat.

**Essai préalable (début de phase 0)** : passer une vingtaine de formules et quelques tableaux tirés de vrais examens dans ce rendu. Si le résultat est insuffisant, on revient à l'option (b), qui demande alors une offre Render avec au moins 2 Go de mémoire. D2 peut attendre la phase 3, mais (a) et (b) changent le dessin de la feuille de réponses : à décider avant la fin de la phase 2.

## 8. Idées hors périmètre

- Espace de réponse réglable pour les questions ouvertes (nombre de lignes par question).
- Mode compact deux colonnes pour les QCM courts.
- Version adaptée : gros caractères, mention « temps supplémentaire ».
- Aperçu du PDF dans le dialogue avant téléchargement.
- Questions liées : groupe de questions partageant un texte ou une image, jamais séparées par le mélange.
- Export Word du sujet.
- Analyse après scan : taux de réussite par question toutes versions confondues, questions mal posées.
- Correction assistée des questions ouvertes scannées (lecture du manuscrit, note suggérée).

## 9. Ordre et dépendances

```
Phase 0 (fidélité) ──> Phase 1 (dialogue + entête) ──> Phase 2 (versions + feuille) ──> Phase 3 (scan)
        ^                                                        ^
        D1                                                       D2
```

Chaque phase est livrable seule, dans sa propre branche et sa propre demande de fusion.
