"""Contenu pédagogique de démonstration (niveau 3ème, préparation BEPC).

IMPORTANT : ces cours sont des exemples pour tester la plateforme. Ils doivent être relus et
validés par un enseignant avant tout usage réel (champ `validated`).
"""

SUBJECTS = [
    ("maths", "Mathématiques"),
    ("francais", "Français"),
    ("anglais", "Anglais"),
    ("svt", "SVT"),
    ("histgeo", "Histoire-Géographie"),
    ("physchim", "Physique-Chimie"),
    ("philo", "Philosophie"),
    ("espagnol", "Espagnol"),
    ("allemand", "Allemand"),
    ("edhc", "EDHC"),
]


def ex(question, choices, correct, explanation, hints=(), difficulty=1):
    return {
        "question": question,
        "choices": list(choices),
        "correct_index": correct,
        "explanation": explanation,
        "hints": list(hints),
        "difficulty": difficulty,
    }


COURSES = [
    {
        "subject": "maths",
        "level": "3e",
        "title": "Le théorème de Thalès",
        "description": "Calculer des longueurs avec des droites parallèles et démontrer un parallélisme.",
        "lessons": [
            {
                "title": "Le théorème de Thalès",
                "content": (
                    "Configuration : ABC est un triangle, M est un point de la droite (AB) et N est un point de la droite (AC). "
                    "On suppose que les droites (MN) et (BC) sont parallèles.\n\n"
                    "Alors les longueurs des côtés des triangles AMN et ABC sont proportionnelles : AM/AB = AN/AC = MN/BC.\n\n"
                    "Méthode : 1) vérifier que les droites sont bien parallèles ; 2) écrire les rapports en respectant les correspondances "
                    "(le sommet A est commun, M est sur (AB), N est sur (AC)) ; 3) utiliser l'égalité de deux rapports (produit en croix) "
                    "pour trouver la longueur cherchée.\n\n"
                    "Exemple : AM = 2, AB = 8 et AN = 1,5. On a AM/AB = 2/8 = 1/4, donc AN/AC = 1/4, soit 1,5/AC = 1/4 et AC = 6."
                ),
                "exercises": [
                    ex(
                        "Dans le triangle ABC, M est sur [AB], N est sur [AC] et (MN) // (BC). On donne AM = 3, AB = 6 et AN = 2. Quelle est la longueur AC ?",
                        ["3", "4", "5", "6"], 1,
                        "AM/AB = 3/6 = 1/2. Donc AN/AC = 1/2, soit 2/AC = 1/2, et AC = 4.",
                        ["Écris l'égalité AM/AB = AN/AC.", "Calcule d'abord AM/AB : combien vaut ce rapport ?"],
                    ),
                    ex(
                        "Même configuration. On donne AM = 2, AB = 5 et BC = 10. Quelle est la longueur MN ?",
                        ["2", "4", "5", "8"], 1,
                        "MN/BC = AM/AB, donc MN = 10 × 2 / 5 = 4.",
                        ["Quel rapport relie MN et BC ?", "Remplace par les valeurs : MN/10 = 2/5."],
                        2,
                    ),
                    ex(
                        "Quelle condition faut-il vérifier avant d'utiliser le théorème de Thalès ?",
                        ["Le triangle ABC est rectangle", "Les droites (MN) et (BC) sont parallèles", "AM = AN", "M est le milieu de [AB]"], 1,
                        "Le théorème de Thalès s'applique quand deux droites sont parallèles dans la configuration du triangle.",
                        ["Relis l'énoncé du théorème : quelle hypothèse est donnée ?"],
                    ),
                ],
            },
            {
                "title": "La réciproque du théorème de Thalès",
                "content": (
                    "Si les points A, M, B sont alignés dans le même ordre que A, N, C et si AM/AB = AN/AC, "
                    "alors les droites (MN) et (BC) sont parallèles.\n\n"
                    "Méthode : calculer séparément les deux rapports AM/AB et AN/AC. S'ils sont égaux (et les points alignés dans le même ordre), "
                    "les droites sont parallèles. S'ils sont différents, les droites ne sont pas parallèles.\n\n"
                    "Attention : pour prouver un parallélisme, on utilise la réciproque, pas le théorème direct."
                ),
                "exercises": [
                    ex(
                        "AM = 2, AB = 6, AN = 3, AC = 9 (points alignés dans le même ordre). Les droites (MN) et (BC) sont-elles parallèles ?",
                        ["Oui, car AM/AB = AN/AC", "Non, car AM ≠ AN", "On ne peut pas savoir", "Oui, car AB < AC"], 0,
                        "AM/AB = 2/6 = 1/3 et AN/AC = 3/9 = 1/3. Les rapports sont égaux : d'après la réciproque, (MN) // (BC).",
                        ["Calcule les deux rapports séparément."],
                        2,
                    ),
                    ex(
                        "AM = 2, AB = 5, AN = 3, AC = 7. Les droites (MN) et (BC) sont-elles parallèles ?",
                        ["Oui", "Non, car 2/5 ≠ 3/7", "Oui, car 2 < 3", "On ne peut pas savoir"], 1,
                        "AM/AB = 2/5 = 0,4 et AN/AC = 3/7 ≈ 0,43. Les rapports sont différents : (MN) et (BC) ne sont pas parallèles.",
                        ["Calcule 2/5 puis 3/7 et compare."],
                        2,
                    ),
                ],
            },
        ],
    },
    {
        "subject": "maths",
        "level": "3e",
        "title": "Équations et inéquations du premier degré",
        "description": "Résoudre des équations et des inéquations avec une inconnue.",
        "lessons": [
            {
                "title": "Résoudre une équation du premier degré",
                "content": (
                    "Résoudre une équation, c'est trouver la valeur de l'inconnue qui rend l'égalité vraie. "
                    "On peut ajouter ou soustraire le même nombre aux deux membres, les multiplier ou les diviser par un même nombre non nul.\n\n"
                    "Exemple : 3x + 5 = 17. On soustrait 5 : 3x = 12. On divise par 3 : x = 4.\n\n"
                    "Vérification : 3 × 4 + 5 = 17, c'est correct."
                ),
                "exercises": [
                    ex("Résous : 2x − 7 = 9.", ["x = 1", "x = 8", "x = 16", "x = −8"], 1,
                       "2x = 9 + 7 = 16, donc x = 8.", ["Commence par ajouter 7 aux deux membres."]),
                    ex("Résous : 5x + 2 = 3x + 10.", ["x = 2", "x = 4", "x = 6", "x = 12"], 1,
                       "5x − 3x = 10 − 2, donc 2x = 8 et x = 4.", ["Regroupe les x d'un côté et les nombres de l'autre."], 2),
                    ex("Résous : 4(x − 1) = 12.", ["x = 2", "x = 3", "x = 4", "x = 13"], 2,
                       "On divise par 4 : x − 1 = 3, donc x = 4.", ["Tu peux diviser les deux membres par 4 avant de développer."], 2),
                ],
            },
            {
                "title": "Résoudre une inéquation",
                "content": (
                    "Une inéquation se résout comme une équation, avec une règle en plus : quand on multiplie ou qu'on divise "
                    "les deux membres par un nombre négatif, on change le sens de l'inégalité.\n\n"
                    "Exemple : 3x − 6 > 0 donc 3x > 6 donc x > 2.\n"
                    "Exemple : −2x ≥ 6. On divise par −2 et le sens change : x ≤ −3."
                ),
                "exercises": [
                    ex("Résous : 3x − 6 > 0.", ["x > 2", "x < 2", "x > −2", "x > 18"], 0,
                       "3x > 6, on divise par 3 (positif) : x > 2.", ["Ajoute 6 aux deux membres, puis divise par 3."]),
                    ex("Résous : −2x ≥ 6.", ["x ≥ −3", "x ≤ −3", "x ≥ 3", "x ≤ 3"], 1,
                       "On divise par −2 : le sens de l'inégalité change, donc x ≤ −3.", ["Par quel nombre divises-tu ? Est-il positif ou négatif ?"], 2),
                    ex("Résous : x + 4 ≤ 10.", ["x ≤ 6", "x ≥ 6", "x ≤ 14", "x ≥ 14"], 0,
                       "On soustrait 4 aux deux membres : x ≤ 6.", ["Soustrais 4 aux deux membres."]),
                ],
            },
        ],
    },
    {
        "subject": "maths",
        "level": "3e",
        "title": "Le théorème de Pythagore",
        "description": "Calculer une longueur dans un triangle rectangle et reconnaître un triangle rectangle.",
        "lessons": [
            {
                "title": "Pythagore et sa réciproque",
                "content": (
                    "Dans un triangle rectangle, le carré de l'hypoténuse (le côté opposé à l'angle droit) est égal à la somme des carrés "
                    "des deux autres côtés. Si ABC est rectangle en A : BC² = AB² + AC².\n\n"
                    "Réciproque : si, dans un triangle, le carré du plus grand côté est égal à la somme des carrés des deux autres côtés, "
                    "alors ce triangle est rectangle (l'angle droit est opposé au plus grand côté).\n\n"
                    "Exemple : ABC rectangle en A avec AB = 3 et AC = 4. BC² = 9 + 16 = 25, donc BC = 5."
                ),
                "exercises": [
                    ex("ABC est rectangle en A, AB = 6 et AC = 8. Quelle est la longueur BC ?", ["10", "14", "12", "48"], 0,
                       "BC² = 6² + 8² = 36 + 64 = 100, donc BC = 10.", ["Quelle est l'hypoténuse ?", "Calcule 6² + 8²."]),
                    ex("ABC est rectangle en A, BC = 13 et AB = 5. Quelle est la longueur AC ?", ["8", "12", "18", "144"], 1,
                       "AC² = BC² − AB² = 169 − 25 = 144, donc AC = 12.", ["BC est l'hypoténuse : écris BC² = AB² + AC²."], 2),
                    ex("Un triangle a pour côtés 7 cm, 24 cm et 25 cm. Est-il rectangle ?",
                       ["Oui, car 7² + 24² = 25²", "Non, car 7 + 24 ≠ 25", "Non, car 25 est trop grand", "On ne peut pas savoir"], 0,
                       "7² + 24² = 49 + 576 = 625 = 25². D'après la réciproque de Pythagore, le triangle est rectangle.",
                       ["Compare le carré du plus grand côté avec la somme des carrés des deux autres."], 2),
                ],
            }
        ],
    },
    {
        "subject": "anglais",
        "level": "3e",
        "title": "Present simple et present continuous",
        "description": "Choisir le bon temps pour parler d'habitudes et d'actions en cours.",
        "lessons": [
            {
                "title": "Choisir le bon temps",
                "content": (
                    "Present simple : habitudes, vérités générales, horaires. Exemples : She goes to school every day. Water boils at 100 °C. "
                    "À la 3e personne du singulier, on ajoute -s (he works). La négation et la question utilisent do/does : "
                    "She doesn't like tea. Does he play football?\n\n"
                    "Present continuous (be + verbe en -ing) : ce qui se passe en ce moment. Exemples : Look! The children are playing in the garden. "
                    "I am studying for my exam this week.\n\n"
                    "Mots repères : always, every day, usually, never → present simple. now, at the moment, look!, listen! → present continuous."
                ),
                "exercises": [
                    ex("She ___ to school every day.", ["go", "goes", "is going", "going"], 1,
                       "« every day » indique une habitude : present simple, avec -es à la 3e personne : goes.", ["Quel mot repère vois-tu dans la phrase ?"]),
                    ex("Look! The children ___ in the garden.", ["play", "plays", "are playing", "is playing"], 2,
                       "« Look! » indique une action en cours : present continuous. Sujet pluriel : are playing.", ["« Look! » annonce une action qui se passe maintenant."]),
                    ex("My brother ___ like coffee.", ["don't", "doesn't", "isn't", "aren't"], 1,
                       "Present simple négatif à la 3e personne du singulier : doesn't + verbe.", ["Quel auxiliaire utilise-t-on avec « he / she / my brother » ?"]),
                    ex("Listen! Someone ___ at the door.", ["knocks", "knock", "is knocking", "are knocking"], 2,
                       "« Listen! » annonce une action en cours : present continuous. « Someone » est singulier : is knocking.", ["Compare avec « Look! »."]),
                ],
            }
        ],
    },
    {
        "subject": "anglais",
        "level": "3e",
        "title": "Le past simple",
        "description": "Parler d'actions terminées dans le passé.",
        "lessons": [
            {
                "title": "Formes et emplois du past simple",
                "content": (
                    "Le past simple exprime des actions terminées dans le passé. Verbes réguliers : verbe + -ed (work → worked). "
                    "Verbes irréguliers à apprendre : go → went, see → saw, have → had, be → was / were.\n\n"
                    "Négation : did not (didn't) + verbe à l'infinitif : He didn't go to school. "
                    "Question : Did + sujet + infinitif ? Did you see the match?\n\n"
                    "Mots repères : yesterday, last week, in 2020, two days ago."
                ),
                "exercises": [
                    ex("Yesterday, he ___ to the market.", ["goes", "went", "go", "gone"], 1,
                       "« Yesterday » indique le passé. Go est irrégulier : went.", ["Quel mot repère vois-tu ?"]),
                    ex("___ you see the match last night?", ["Do", "Are", "Did", "Were"], 2,
                       "Question au past simple : Did + sujet + infinitif.", ["Quel auxiliaire sert à poser une question au passé ?"]),
                    ex("They didn't ___ their homework.", ["did", "do", "done", "doing"], 1,
                       "Après didn't, on utilise l'infinitif sans « to » : do.", ["Après didn't, le verbe change-t-il de forme ?"]),
                ],
            }
        ],
    },
    {
        "subject": "francais",
        "level": "3e",
        "title": "Le passé simple",
        "description": "Reconnaître et conjuguer le passé simple dans un récit.",
        "lessons": [
            {
                "title": "Le passé simple des verbes du 1er groupe",
                "content": (
                    "Le passé simple s'emploie surtout à l'écrit, dans les récits, pour les actions principales terminées. "
                    "Il est le plus fréquent aux 3es personnes.\n\n"
                    "Verbes du 1er groupe (en -er) : terminaisons -ai, -as, -a, -âmes, -âtes, -èrent. Exemple : chanter → il chanta, ils chantèrent.\n\n"
                    "Attention : au 1er groupe, la 3e personne du singulier se termine par -a, sans -t."
                ),
                "exercises": [
                    ex("Conjugue « chanter » au passé simple : il ___", ["chantait", "chanta", "chantât", "chantera"], 1,
                       "1er groupe, 3e personne du singulier : -a. Il chanta.", ["Quelle est la terminaison de la 3e personne du singulier au 1er groupe ?"]),
                    ex("Conjugue « parler » au passé simple : ils ___", ["parlèrent", "parlaient", "parleront", "parlent"], 0,
                       "1er groupe, 3e personne du pluriel : -èrent. Ils parlèrent.", ["« -aient » est l'imparfait."]),
                    ex("Quelle phrase est au passé simple ?",
                       ["Il marchait vers le village.", "Il marcha vers le village.", "Il marchera vers le village.", "Il a marché vers le village."], 1,
                       "« marcha » est le passé simple. « marchait » est à l'imparfait, « marchera » au futur, « a marché » au passé composé.",
                       ["Repère la terminaison -a sans -t."]),
                ],
            },
            {
                "title": "Le passé simple de quelques verbes fréquents",
                "content": (
                    "2e groupe (finir) et verbes comme partir : terminaisons -is, -is, -it, -îmes, -îtes, -irent. "
                    "Exemple : finir → il finit, nous finîmes, ils finirent.\n\n"
                    "Avoir : j'eus, tu eus, il eut, nous eûmes, vous eûtes, ils eurent.\n"
                    "Être : je fus, tu fus, il fut, nous fûmes, vous fûtes, ils furent.\n\n"
                    "Astuce : le passé simple fait avancer le récit (« que s'est-il passé alors ? »), alors que l'imparfait décrit."
                ),
                "exercises": [
                    ex("Conjugue « finir » au passé simple : nous ___", ["finissions", "finîmes", "finirons", "finissons"], 1,
                       "2e groupe, 1re personne du pluriel : -îmes. Nous finîmes.", ["Regarde la liste des terminaisons en -is, -it, -îmes…"], 2),
                    ex("Conjugue « avoir » au passé simple : elle ___", ["avait", "eut", "aura", "a eu"], 1,
                       "Avoir, 3e personne du singulier : eut.", ["Le radical est « eu- »."], 2),
                    ex("Conjugue « être » au passé simple : ils ___", ["étaient", "seront", "furent", "ont été"], 2,
                       "Être, 3e personne du pluriel : furent.", ["Pense à « il fut »."], 2),
                ],
            },
        ],
    },
]
