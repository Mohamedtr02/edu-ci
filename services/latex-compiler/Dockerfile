# Service de compilation LaTeX d'Edu-CI (Tectonic), isolé de l'API.
FROM alpine:3.22

RUN apk add --no-cache tectonic mupdf-tools fontconfig ttf-dejavu python3 \
 && python3 -m venv /venv \
 && /venv/bin/pip install --no-cache-dir "fastapi>=0.115" "uvicorn>=0.30"

RUN adduser -D -h /home/compiler compiler
USER compiler
WORKDIR /home/compiler/app
COPY --chown=compiler educi.cls warmup.tex ./

# Préchauffage : télécharge une fois les packages courants (et standalone pour les figures) dans le cache de l'image.
RUN mkdir -p /tmp/warm && cp educi.cls warmup.tex /tmp/warm/ && cd /tmp/warm \
 && tectonic --untrusted warmup.tex \
 && printf '%s\n' '\documentclass[tikz,border=3pt]{standalone}' '\usepackage{amsmath,amssymb,xcolor}' \
      '\usetikzlibrary{calc,arrows.meta,positioning,patterns,angles,quotes,intersections}' \
      '\usepackage{pgfplots}' '\pgfplotsset{compat=1.18}' '\usepackage{tkz-tab}' \
      '\begin{document}\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}' \
      '\begin{tikzpicture}\begin{axis}\addplot {x^2};\end{axis}\end{tikzpicture}' \
      '\begin{tikzpicture}\tkzTabInit{$x$/1,$f(x)$/1}{$0$,$1$}\tkzTabLine{,+,}\end{tikzpicture}\end{document}' > fig.tex \
 && tectonic --untrusted fig.tex \
 && cd / && rm -rf /tmp/warm

# Après le préchauffage : modifier le service ne retélécharge pas les packages LaTeX.
COPY --chown=compiler app.py ./

ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "/venv/bin/uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
