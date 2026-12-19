#!/bin/bash
# Instala o pipeline e baixa o modelo uma única vez. Pode ser interrompido e repetido.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.homebrew/bin:/opt/homebrew/bin:$HOME/.local/bin:$PATH"
LAR="${LTX_LAR:-$HOME/ltx-local}"; REPO="$LAR/ltx-2-mlx"
CODIGO=https://github.com/dgrauet/ltx-2-mlx.git; COMMIT=fb838fbdde30b8f93b6bdf27099528946181c524
sim(){ read -r -p "$1 [s/N] " r; [[ "$r" =~ ^[sS] ]]; }
for p in git ffmpeg uv; do command -v $p >/dev/null || { echo "Falta $p. Instale com: brew install $p"; exit 1; }; done
mkdir -p "$LAR"
if [ ! -x "$REPO/.venv/bin/ltx-2-mlx" ]; then
  echo "Vou instalar o pipeline MLX de código aberto em $REPO"; sim "Instalar?" || exit 0
  [ -d "$REPO/.git" ] || git clone "$CODIGO" "$REPO"
  git -C "$REPO" checkout -q "$COMMIT"
  (cd "$REPO" && uv sync --frozen)
fi
PY="$REPO/.venv/bin/python"
DADOS="$("$PY" gerar.py verificar --so-pacote)"
HF="$(sed -n 1p <<<"$DADOS")"; DEST="$(sed -n 2p <<<"$DADOS")"
if ! "$PY" gerar.py verificar; then
  echo; echo "Modelo: $HF"
  echo "1. Entre em https://huggingface.co/$HF e aceite a licença com a sua conta."
  echo "2. O download vai para $DEST (cerca de 28 GB no q4; o q8 é maior)."
  sim "Já aceitou a licença e quer baixar agora?" || exit 0
  command -v hf >/dev/null || uv tool install "huggingface_hub[cli]"
  hf auth whoami >/dev/null 2>&1 || hf auth login
  if ! hf download "$HF" transformer-distilled.safetensors --dry-run >/dev/null 2>&1; then
    echo
    echo "A conta do Hugging Face ainda não tem acesso a $HF."
    echo "Abra https://huggingface.co/$HF , entre com a mesma conta do login e clique em Agree."
    echo "A aprovação é automática. Depois rode de novo: ./video instalar"
    exit 1
  fi
  hf download "$HF" --local-dir "$DEST" \
    --exclude "transformer-dev*" \
    --exclude "*distilled-lora*" \
    --exclude "vae_*_av*" \
    --exclude "temporal_upscaler*"
  "$PY" gerar.py verificar
fi
echo; echo "Pronto. Teste com: ./video gerar exemplo-atleta"
