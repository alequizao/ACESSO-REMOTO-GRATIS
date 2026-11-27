#!/bin/bash
# Publica o Alequizão Remoto em https://alequizao.com/remoto/
#   ./publicar.sh [nova-versao]      ex.: ./publicar.sh 1.1.0   (sem argumento: usa a VERSAO atual de agente/mouse.py)
# Faz: sobe a versão (agente, tela local, página do site), confere (py_compile, node --check, pytest), gera o
# instalador (pacote/build.sh) e publica instalador + versao.json + manifesto.json (sha256) + agente/ + página + api.
# ATUALIZAÇÃO FORÇADA: os PCs instalados leem o manifesto ao iniciar e a cada 2 min, baixam, conferem o sha256 e
# reiniciam sozinhos; a tela local e a página do site recarregam sozinhas quando a versão muda.
# Desenvolvido por Alequizão (instagram.com/alequizao)
set -e; cd "$(dirname "$0")"
W=/www/wwwroot/alequizao.com/remoto
WV=/www/wwwroot/alequizao.com/mouse   # endereço antigo: só repassa para /remoto (PCs antigos)
P() { printf '[%3s%%] %s\n' "$1" "$2"; }

ATUAL=$(sed -n "s/^VERSAO = '\([0-9.]*\)'.*/\1/p" agente/mouse.py)
V=${1:-$ATUAL}
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "versão inválida: $V"; exit 1; }
NO_AR=$(python3 -c "import json;print(json.load(open('$W/versao.json'))['versao'])" 2>/dev/null || echo 0.0.0)
if [ "$V" != "$NO_AR" ] && [ "$(printf '%s\n%s\n' "$NO_AR" "$V" | sort -V | tail -1)" != "$V" ]; then
  echo "a versão só sobe: no ar está $NO_AR, pedida $V"; exit 1
fi

P 0 "versão $ATUAL → $V"
if [ "$V" != "$ATUAL" ]; then
  sed -i "s/^VERSAO = '$ATUAL'/VERSAO = '$V'/" agente/mouse.py
fi
# tela local e página do site: troca qualquer versão anterior pela nova
for f in agente/web/*.js; do sed -i -E "s/var VERSAO = '[0-9.]+'/var VERSAO = '$V'/" "$f"; done
for f in agente/web/*.html; do sed -i -E "s/\?v=[0-9]+\.[0-9]+\.[0-9]+/?v=$V/g" "$f"; done
sed -i -E "s/var VERSAO='[0-9.]+'/var VERSAO='$V'/; s/\?v=[0-9]+\.[0-9]+\.[0-9]+/?v=$V/g; s/versão [0-9]+\.[0-9]+\.[0-9]+ ·/versão $V ·/; s/\"softwareVersion\":\"[0-9.]+\"/\"softwareVersion\":\"$V\"/" site/index.html
# acesso pelo celular/navegador (1.5.0): versão da página, cache-buster e versao.json
sed -i -E "s/var VERSAO = '[0-9.]+'/var VERSAO = '$V'/" site/web/web.js
sed -i -E "s/(teclas|web)\.(js|css)\?v=[0-9]+\.[0-9]+\.[0-9]+/\1.\2?v=$V/g; s/\"softwareVersion\":\"[0-9.]+\"/\"softwareVersion\":\"$V\"/" site/web/index.html
printf '{"versao":"%s"}\n' "$V" > site/web/versao.json

P 5 "conferindo o código (py_compile, node --check)"
for f in agente/*.py; do python3 -m py_compile "$f"; done
for f in agente/web/*.js; do node --check "$f"; done
for f in site/web/*.js; do node --check "$f"; done
php -l site/api/encontro.php >/dev/null; php -l site/api/sinc.php >/dev/null

P 10 "testes (pytest)"
.venv/bin/pytest -q -p no:cacheprovider | tail -1

P 20 "instalador (pacote/build.sh)"
bash pacote/build.sh | sed 's/^/        /'
[ "$(python3 -c "import json;print(json.load(open('pacote/dist/versao.json'))['versao'])")" = "$V" ] || { echo "build com versão errada"; exit 1; }

P 80 "publicando em $W"
mkdir -p "$W/api" "$W/_dados"
NOVO="$W/agente.novo.$$"; rm -rf "$NOVO"; mkdir -p "$NOVO/web"
cp agente/*.py "$NOVO/"; cp agente/web/*.{html,js,css,png,ico} "$NOVO/web/"
( cd agente && find . -maxdepth 2 -type f \( -name '*.py' -o -name '*.js' -o -name '*.css' -o -name '*.html' -o -name '*.png' -o -name '*.ico' \) \
    -not -path './__pycache__/*' | sed 's#^\./##' | sort ) > "$NOVO.lista"
rm -rf "$W/agente.velho"; [ -d "$W/agente" ] && mv "$W/agente" "$W/agente.velho"; mv "$NOVO" "$W/agente"; rm -rf "$W/agente.velho"
cp site/api/encontro.php site/api/sinc.php "$W/api/"; cp site/_dados/.htaccess "$W/_dados/"; cp site/.htaccess "$W/.htaccess"; cp site/sitemap.xml site/llms.txt "$W/"; python3 docs/gerar_manual.py "$V" >/dev/null && mkdir -p "$W/manual/img" && cp site/manual/index.html "$W/manual/" && cp site/manual/img/*.png "$W/manual/img/"; mkdir -p "$WV"; cp site/mouse.htaccess "$WV/.htaccess"
mkdir -p "$W/web"; cp site/web/* "$W/web/"
# ponte da VPS (PCs pela internet + WebSocket do navegador): só reinicia se mudou
PD=/opt/alequizao-mouse-ponte
if ! cmp -s ponte/ponte_servidor.py "$PD/ponte_servidor.py"; then
  cp ponte/ponte_servidor.py "$PD/ponte_servidor.py"; systemctl restart alequizao-mouse-ponte; echo "        ponte atualizada e reiniciada"
fi
cp pacote/dist/Alequizao-Mouse-Instalador.exe "$W/Alequizao-Mouse-Instalador.exe.tmp"; mv "$W/Alequizao-Mouse-Instalador.exe.tmp" "$W/Alequizao-Mouse-Instalador.exe"
TAM_MB=$(python3 -c "import os;print(round(os.path.getsize('pacote/dist/Alequizao-Mouse-Instalador.exe')/1048576))")
sed -E "s/versão $V · [0-9]+ MB/versão $V · $TAM_MB MB/" site/index.html > "$W/index.html.tmp"; mv "$W/index.html.tmp" "$W/index.html"
# manifesto por último (é ele que dispara a atualização nos PCs) e versao.json (recarrega as páginas)
python3 - "$V" "$NOVO.lista" "$W/manifesto.json.tmp" <<'EOF'
import json, sys, hashlib
v, lista, destino = sys.argv[1], [l.strip() for l in open(sys.argv[2]) if l.strip()], sys.argv[3]
json.dump({'versao': v, 'arquivos': lista,
           'sha256': {a: hashlib.sha256(open('agente/' + a, 'rb').read()).hexdigest() for a in lista},
           'tam': {a: __import__('os').path.getsize('agente/' + a) for a in lista}},
          open(destino, 'w'), indent=1)
EOF
rm -f "$NOVO.lista"
mv "$W/manifesto.json.tmp" "$W/manifesto.json"
cp pacote/dist/versao.json "$W/versao.json.tmp"; mv "$W/versao.json.tmp" "$W/versao.json"
chown -R www:www "$W"; find "$W" -type f -exec chmod 644 {} +; find "$W" -type d -exec chmod 755 {} +

P 90 "conferindo no ar"
ok=1
c=$(curl -s -o /dev/null -w '%{http_code}' "https://alequizao.com/remoto/?v=$V"); echo "        página: $c"; [ "$c" = 200 ] || ok=0
curl -s "https://alequizao.com/remoto/?t=$(date +%s)" | grep -q "var VERSAO='$V'" && echo "        página mostra $V" || { echo "        página NÃO mostra $V"; ok=0; }
for j in versao.json manifesto.json; do
  vv=$(curl -s "https://alequizao.com/remoto/$j?t=$(date +%s)" | python3 -c "import json,sys;print(json.load(sys.stdin)['versao'])" 2>/dev/null)
  echo "        $j: $vv"; [ "$vv" = "$V" ] || ok=0
done
c=$(curl -s -o /dev/null -w '%{http_code}' "https://alequizao.com/remoto/Alequizao-Mouse-Instalador.exe?v=$V"); echo "        instalador: $c"; [ "$c" = 200 ] || ok=0
c=$(curl -s -o /dev/null -w '%{http_code}' "https://alequizao.com/remoto/agente/mouse.py?v=$V"); echo "        agente/mouse.py: $c"; [ "$c" = 200 ] || ok=0
vv=$(curl -s "https://alequizao.com/remoto/web/versao.json?t=$(date +%s)" | python3 -c "import json,sys;print(json.load(sys.stdin)['versao'])" 2>/dev/null); echo "        web/versao.json: $vv"; [ "$vv" = "$V" ] || ok=0
systemctl is-active -q alequizao-mouse-ponte && echo "        ponte: ativa" || { echo "        ponte: PARADA"; ok=0; }
[ $ok = 1 ] || { echo "ERRO: algo não está no ar como esperado"; exit 1; }

P 95 "e-mail de aviso"
SENHA_SMTP=$(grep -o 'Senha de app:\*\* `[^`]*`' /root/.claude/skills/email-smtp-alequizao/SKILL.md | sed 's/.*`\(.*\)`/\1/; s/ //g')
SENHA_SMTP="$SENHA_SMTP" python3 - "$V" "$TAM_MB" <<'EOF' || echo "        (e-mail não enviado)"
import smtplib, sys, ssl, os
from email.message import EmailMessage
v, tam = sys.argv[1], sys.argv[2]
m = EmailMessage()
m['Subject'] = f'Alequizão Remoto v{v} publicado'
m['From'] = 'Alequizão Remoto <alequizao.dev@gmail.com>'
m['To'] = 'alequizao.dev@gmail.com'
m.set_content(f'''Nova versão {v} do Alequizão Remoto publicada.

Página: https://alequizao.com/remoto/
Instalador Windows ({tam} MB): https://alequizao.com/remoto/Alequizao-Mouse-Instalador.exe?v={v}
Pelo celular/navegador: https://alequizao.com/remoto/web/

Atualização forçada: os PCs já instalados baixam, conferem (sha256) e reiniciam sozinhos em até 2 minutos
(os que ainda estão na 1.0.0 conferem a cada 10 minutos). A tela do Alequizão Remoto recarrega sozinha.

Desenvolvido por Alequizão — https://instagram.com/alequizao''')
with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=ssl.create_default_context(), timeout=30) as s:
    s.login('alequizao.dev@gmail.com', os.environ['SENHA_SMTP']); s.send_message(m)
print('        e-mail enviado para alequizao.dev@gmail.com')
EOF
P 100 "publicado v$V ($TAM_MB MB): https://alequizao.com/remoto/"
