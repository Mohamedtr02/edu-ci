% Classe Edu-CI : une leçon par fichier.
% Les métadonnées et environnements ci-dessous sont aussi lus par la plateforme
% (recherche par titre, blocs envoyés au tuteur, questions corrigées automatiquement) :
% voir backend/app/services/latex_lesson.py. Garder les deux en accord.
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{educi}[2026/10/25 Edu-CI lecon]
\LoadClass[11pt,a4paper]{article}

\RequirePackage[french]{babel}
\RequirePackage{amsmath,amssymb}
\RequirePackage{graphicx}
\RequirePackage{tikz}
\usetikzlibrary{calc,arrows.meta,positioning,patterns,angles,quotes,intersections}
\RequirePackage{pgfplots}  % courbes de fonctions : environnement axis dans un tikzpicture
\pgfplotsset{compat=1.18}
\RequirePackage{tkz-tab}   % tableaux de signes et de variations
\RequirePackage{xcolor}
\RequirePackage{tcolorbox}
\tcbuselibrary{skins,breakable}
\RequirePackage[margin=2cm]{geometry}
\RequirePackage{enumitem}
\RequirePackage{array}
% Pas de hyperref : il impose une deuxième passe de compilation (environ 40 % de temps en plus).

% --- Métadonnées ---
\newcommand{\matiere}[1]{\def\@matiere{#1}}
\newcommand{\niveau}[1]{\def\@niveau{#1}}
\newcommand{\serie}[1]{\def\@serie{#1}}
\newcommand{\chapitre}[1]{\def\@chapitre{#1}}
\newcommand{\lecon}[1]{\def\@lecon{#1}}
\newcommand{\titresalternatifs}[1]{}
\newcommand{\motscles}[1]{}
\newcommand{\source}[1]{}
\matiere{}\niveau{}\serie{}\chapitre{}\lecon{}

\definecolor{educivert}{HTML}{0B6B3A}
\definecolor{educiorange}{HTML}{E8730C}

\AtBeginDocument{%
  \begin{center}
    {\small\color{educivert}\textsc{\@matiere\ -- \@niveau\ifx\@serie\@empty\else\ \@serie\fi\ifx\@chapitre\@empty\else\ -- \@chapitre\fi}}\\[4pt]
    {\LARGE\bfseries \@lecon}
  \end{center}
  \vspace{6pt}}

% --- Blocs pédagogiques ---
\newtcolorbox{definition}[1][]{breakable,colback=educivert!6,colframe=educivert,title={Définition\ifx\relax#1\relax\else\ -- #1\fi}}
\newtcolorbox{propriete}[1][]{breakable,colback=blue!4,colframe=blue!50!black,title={Propriété\ifx\relax#1\relax\else\ -- #1\fi}}
\newtcolorbox{theoreme}[1][]{breakable,colback=blue!4,colframe=blue!50!black,title={Théorème\ifx\relax#1\relax\else\ -- #1\fi}}
\newtcolorbox{methode}[1][]{breakable,colback=educiorange!6,colframe=educiorange,title={Méthode\ifx\relax#1\relax\else\ -- #1\fi}}
\newtcolorbox{exemple}[1][]{breakable,colback=gray!5,colframe=gray!60,title={Exemple\ifx\relax#1\relax\else\ -- #1\fi}}
\newtcolorbox{remarque}[1][]{breakable,colback=white,colframe=gray!40,title={Remarque\ifx\relax#1\relax\else\ -- #1\fi}}

% --- Questions corrigées automatiquement par la plateforme ---
% Dans le PDF : énoncé et choix, sans marquer la bonne réponse ; indices et corrections restent sur la plateforme.
\newcounter{educiq}
\newcommand{\bonne}[1]{\item #1}
\newcommand{\mauvaise}[1]{\item #1}
\newcommand{\indice}[1]{}
\newcommand{\correction}[1]{}
% Options entre crochets (difficulte=2, partiel, unite=cm) : lues par la plateforme, ignorées dans le PDF.
\newif\ifeduci@insq  % dans une sous-question : le QCM est présenté comme tel, sans nouveau numéro
\newcommand{\educiquestion}[1]{\ifeduci@insq\par\smallskip\noindent\textit{QCM :} #1\else\stepcounter{educiq}\par\medskip\noindent\textbf{Question \arabic{educiq}.} #1\fi}
\newenvironment{qcm}[2][]{%
  \educiquestion{#2}
  \begin{enumerate}[label=\Alph*.,itemsep=1pt]}{\end{enumerate}}
\newenvironment{vraifaux}[3][]{% énoncé, vrai|faux
  \educiquestion{#2}\par\noindent\hspace{1.5em}$\square$ Vrai\qquad $\square$ Faux\par}{}
\newenvironment{courte}[3][]{% énoncé, réponses acceptées
  \educiquestion{#2}\par\noindent Réponse : \rule{6cm}{0.4pt}\par}{}
% \numerique s'emploie en commande (\numerique{énoncé}{réponse}{tolérance})
% ou en environnement pour ajouter \indice et \correction : \begin{numerique}{…}{…}{…} … \end{numerique}
\newcommand{\numerique}[4][]{% énoncé, réponse, tolérance
  \educiquestion{#2}\par\noindent Réponse : \rule{3cm}{0.4pt}\par}
\def\endnumerique{}  % (\newcommand refuse les noms commençant par \end)

% --- Exercices et sous-questions ---
% \begin{exercice}[id=ex1, titre={Mesure principale}, niveau=fixation] énoncé… \end{exercice}
% \begin{question}[id=a, type=demonstration] texte, \reponse{…}, \critere{…}, QCM éventuel \end{question}
% Les identifiants (id) restent stables quand on insère ou déplace des questions : la plateforme y rattache les
% réponses des élèves. \reponse et \critere restent sur la plateforme (absents du PDF de l'élève).
\newcounter{educiexo}
\newcounter{educisq}[educiexo]
\pgfkeys{/educi/.cd, id/.initial={}, titre/.initial={}, niveau/.initial={}, type/.initial={}, bareme/.initial={}, .unknown/.code={}}
\newenvironment{exercice}[1][]{%
  \pgfkeys{/educi/.cd, titre={}, #1}\pgfkeysgetvalue{/educi/titre}{\educi@titre}%
  \stepcounter{educiexo}\par\bigskip\noindent
  {\large\bfseries\color{educivert}Exercice \arabic{educiexo}\ifx\educi@titre\@empty\else\ -- \educi@titre\fi}\par\smallskip}%
  {\par}
\newenvironment{question}[1][]{%
  \stepcounter{educisq}\educi@insqtrue\par\smallskip\noindent\textbf{\alph{educisq})}\ }%
  {\par}
\newcommand{\reponse}[1]{}
\newcommand{\critere}[1]{}

% --- Démonstration à étapes : \begin{etapes}{Consigne} \etape{…} \etape{…} \end{etapes} ---
% Les étapes s'écrivent dans le BON ordre (lu par la plateforme, qui les mélange pour l'élève).
% Dans le PDF : imprimées mélangées (paires puis impaires), avec une case pour les numéroter.
\newcounter{educistep}
\newcount\educi@k
\newcommand{\etape}[1]{}
\newenvironment{etapes}[2][]{%
  \educiquestion{#2}\par\noindent\textit{Numérote les étapes dans le bon ordre.}%
  \setcounter{educistep}{0}%
  \def\etape##1{\stepcounter{educistep}\expandafter\gdef\csname educi@etape@\arabic{educistep}\endcsname{##1}}}%
  {\begin{enumerate}[label=\Alph*.,itemsep=1pt]%
   \educi@k=2 \loop\ifnum\educi@k<\numexpr\value{educistep}+1\relax
     \item \rule{1cm}{0.4pt}\quad\csname educi@etape@\the\educi@k\endcsname\advance\educi@k by 2 \repeat
   \educi@k=1 \loop\ifnum\educi@k<\numexpr\value{educistep}+1\relax
     \item \rule{1cm}{0.4pt}\quad\csname educi@etape@\the\educi@k\endcsname\advance\educi@k by 2 \repeat
   \end{enumerate}}
