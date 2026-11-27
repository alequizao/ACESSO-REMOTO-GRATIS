#!/usr/bin/env bash
# Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
# Empacotamento para Windows — gerado 100% no Linux.
# Uso:  bash pacote/build.sh          (idempotente; reaproveita pacote/cache/)
# Saída: pacote/dist/Alequizao-Mouse-Instalador.exe + pacote/dist/versao.json
set -euo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAIZ="$(dirname "$AQUI")"
AGENTE="$RAIZ/agente"
ICONE="$RAIZ/icone/icone.ico"
PIP="$RAIZ/.venv/bin/pip"
CACHE="$AQUI/cache"
WHEELS="$CACHE/wheels"
STAGE="$AQUI/stage"
DIST="$AQUI/dist"
NOME_EXE="Alequizao-Mouse-Instalador.exe"

PY_VER="3.12.10"
PY_ZIP="python-${PY_VER}-embed-amd64.zip"
PY_URL="https://www.python.org/ftp/python/${PY_VER}/${PY_ZIP}"
PY_PTH="python312._pth"
# typing_extensions entra explícito: o pip avalia os marcadores com o Python do venv (3.14),
# não com o alvo 3.12, e deixaria de fora essa dependência do aiohttp.
DEPS="aiohttp cryptography pystray pillow typing_extensions"

passo() { printf '\n[%3d%%] %s\n' "$1" "$2"; }

# ---------------------------------------------------------------- a. versão
passo 0 "Lendo a versão em agente/mouse.py"
VERSAO="$(grep -m1 -E "^VERSAO\s*=\s*['\"]" "$AGENTE/mouse.py" | sed -E "s/^VERSAO\s*=\s*['\"]([^'\"]+)['\"].*/\1/")"
[[ "$VERSAO" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "ERRO: VERSAO inválida em mouse.py: '$VERSAO'"; exit 1; }
echo "       versão $VERSAO"
for f in makensis unzip curl sha256sum; do command -v "$f" >/dev/null || { echo "ERRO: falta o programa $f"; exit 1; }; done
[[ -x "$PIP" ]] || { echo "ERRO: pip do venv não encontrado em $PIP"; exit 1; }
[[ -f "$ICONE" ]] || { echo "ERRO: ícone não encontrado em $ICONE"; exit 1; }

mkdir -p "$CACHE" "$WHEELS" "$DIST"
rm -rf "$STAGE"
mkdir -p "$STAGE"

# ---------------------------------------------------------------- b. Python embeddable
passo 5 "Python embeddable $PY_VER (amd64)"
if [[ ! -s "$CACHE/$PY_ZIP" ]]; then
    echo "       baixando $PY_URL"
    curl -fsSL --retry 3 -o "$CACHE/$PY_ZIP.parte" "$PY_URL"
    mv "$CACHE/$PY_ZIP.parte" "$CACHE/$PY_ZIP"
else
    echo "       usando o cache $CACHE/$PY_ZIP"
fi
mkdir -p "$STAGE/python"
unzip -q -o "$CACHE/$PY_ZIP" -d "$STAGE/python"
[[ -f "$STAGE/python/$PY_PTH" ]] || { echo "ERRO: $PY_PTH não veio no zip"; exit 1; }
printf 'python312.zip\n.\nLib/site-packages\n\nimport site\n' > "$STAGE/python/$PY_PTH"
passo 15 "Python pronto em stage/python"

# ---------------------------------------------------------------- c. dependências Windows
passo 20 "Baixando as wheels win_amd64 (cache em pacote/cache/wheels)"
# shellcheck disable=SC2086
"$PIP" download -q -d "$WHEELS" --platform win_amd64 --only-binary=:all: \
    --python-version 3.12 --implementation cp $DEPS
SP="$STAGE/python/Lib/site-packages"
mkdir -p "$SP"
passo 35 "Instalando as dependências em stage/python/Lib/site-packages"
# shellcheck disable=SC2086
"$PIP" install -q --target "$SP" --no-index --find-links "$WHEELS" \
    --platform win_amd64 --only-binary=:all: --python-version 3.12 --implementation cp \
    --no-compile --upgrade $DEPS
find "$SP" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -rf "$SP/bin"
for m in aiohttp cryptography pystray PIL; do
    [[ -d "$SP/$m" ]] || { echo "ERRO: módulo $m não ficou em site-packages"; exit 1; }
done
[[ -f "$SP/typing_extensions.py" ]] || { echo "ERRO: typing_extensions não ficou em site-packages"; exit 1; }
passo 45 "Dependências instaladas ($(du -sh "$SP" | cut -f1))"

# ---------------------------------------------------------------- d. agente + ícone
passo 48 "Copiando agente/ e o ícone"
mkdir -p "$STAGE/agente"
cp "$AGENTE"/*.py "$STAGE/agente/"
cp -r "$AGENTE/web" "$STAGE/agente/web"
find "$STAGE/agente" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp "$ICONE" "$STAGE/icone.ico"

# teste de importação com o Python de Windows sob wine (pulado com SEM_WINE=1 ou sem wine instalado)
if [[ -z "${SEM_WINE:-}" ]] && command -v wine >/dev/null; then
    # prefixo do wine fica em ~/.cache (pesa ~1 GB); reaproveita o de outro projeto se já existir
    PREFIXO="${XDG_CACHE_HOME:-$HOME/.cache}/alequizao-terminal-wine"
    [[ -d "$PREFIXO/drive_c" ]] || PREFIXO="${XDG_CACHE_HOME:-$HOME/.cache}/alequizao-mouse-wine"
    export WINEPREFIX="$PREFIXO" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml=" DISPLAY=
    passo 50 "Testando as importações no python.exe sob wine (prefixo em $WINEPREFIX)"
    mkdir -p "$WINEPREFIX"
    TESTE="import sys; sys.path.insert(0, 'agente'); import aiohttp.web, cryptography.hazmat.primitives.ciphers.aead, pystray, PIL.Image, typing_extensions, mouse; print('IMPORTS_OK', mouse.VERSAO, mouse.we.EH_WINDOWS)"
    SAIDA_WINE="$(cd "$STAGE" && timeout 900 wine python/python.exe -I -c "$TESTE" 2>&1 || true)"
    if grep -q IMPORTS_OK <<< "$SAIDA_WINE"; then
        echo "       $(grep IMPORTS_OK <<< "$SAIDA_WINE" | tr -d '\r') (wine)"
    else
        echo "ERRO: importação falhou no python.exe sob wine:"; echo "$SAIDA_WINE" | tail -15; exit 1
    fi
    wineserver -k >/dev/null 2>&1 || true
    find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} +
else
    echo "       (teste sob wine pulado)"
fi

# ---------------------------------------------------------------- e. lançador
passo 60 "Gerando o lançador (Alequizao Mouse.exe)"
makensis -V2 -NOCD -DVERSAO="$VERSAO" -DSTAGE="$STAGE" "$AQUI/lancador.nsi"
[[ -s "$STAGE/Alequizao Mouse.exe" ]] || { echo "ERRO: lançador não foi gerado"; exit 1; }

# ---------------------------------------------------------------- f. instalador
passo 70 "Gerando o instalador (NSIS, LZMA sólido) — pode demorar"
INSTALADOR="$DIST/$NOME_EXE"
rm -f "$INSTALADOR"
makensis -V2 -NOCD -DVERSAO="$VERSAO" -DSTAGE="$STAGE" -DSAIDA="$INSTALADOR" "$AQUI/instalador.nsi"
[[ -s "$INSTALADOR" ]] || { echo "ERRO: instalador não foi gerado"; exit 1; }

# ---------------------------------------------------------------- g. versao.json
passo 95 "Gravando dist/versao.json"
TAMANHO="$(stat -c %s "$INSTALADOR")"
SHA="$(sha256sum "$INSTALADOR" | cut -d' ' -f1)"
QUANDO="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf '{"versao": "%s", "arquivo": "%s", "tamanho": %s, "sha256": "%s", "quando": "%s"}\n' \
    "$VERSAO" "$NOME_EXE" "$TAMANHO" "$SHA" "$QUANDO" > "$DIST/versao.json"

passo 100 "Pronto"
echo "       instalador: $INSTALADOR"
echo "       tamanho:    $TAMANHO bytes ($(numfmt --to=iec --suffix=B "$TAMANHO"))"
echo "       sha256:     $SHA"
echo "       versão:     $VERSAO"
