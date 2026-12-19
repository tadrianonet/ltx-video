# ltx-video

Coloque um prompt e as referências em uma pasta, rode um comando e receba um MP4 com áudio. Usa o LTX-2.5 Fast no próprio Mac (MLX/Metal), sem API paga. Depois do download do modelo, a geração roda offline.

## Primeira vez

```bash
cd ~/Documents/projects/models-local/ltx-video
./video instalar
./video gerar exemplo-atleta
```

O modelo fica em `~/ltx-local` e é o mesmo do `GERAR_COM_LTX.command` do trailer: baixa uma vez só.

## No dia a dia

```bash
./video novo meu-video        # cria pedidos/meu-video com um prompt.txt
./video gerar meu-video       # gera; repita para obter outra versão
./video todos                 # gera os pedidos novos ou alterados
./video lista
./video verificar
```

Direto do terminal:

```bash
./video rapido "Slow dolly-in on the athlete. Audio: arena ambience, deep breath." -i ~/Desktop/foto.jpg --formato 9:16 --duracao 5
```

O resultado vai para `saidas/<pedido>/`, com um `.json` ao lado que guarda prompt, seed, tempo e memória.

## A pasta do pedido

| Arquivo | Efeito |
|---|---|
| `prompt.txt` | obrigatório |
| uma imagem, com qualquer nome | vira o primeiro quadro |
| `inicio.jpg` e `fim.jpg` | o vídeo vai de uma imagem até a outra |
| três ou mais imagens | distribuídas ao longo do vídeo, em ordem alfabética |
| um áudio (`.wav`, `.mp3`, `.m4a`) | o vídeo é gerado em cima desse áudio |

Sem imagem, o vídeo nasce só do texto. Sem áudio, o modelo cria o som a partir do prompt.
Aceita JPG, PNG, WEBP e HEIC. A imagem é cortada no centro para o formato do vídeo; os originais não mudam.

A referência é um **quadro do vídeo**, não um "personagem" para pôr em outra cena. Para outra cena, comece por uma foto nela.

## Opções do prompt.txt

Ficam antes da linha `---`. Todas são opcionais.

| Opção | Valores | Padrão |
|---|---|---|
| `formato` | 9:16, 16:9, 1:1, 4:5 | 9:16 |
| `duracao` | 1 a 20 segundos | 5, ou a duração do áudio |
| `qualidade` | rascunho, media, alta | rascunho |
| `seed` | número; fixe para repetir um resultado | aleatória |

Em 9:16: rascunho 576x1024, media 704x1280, alta 1080x1920. Se faltar memória, o script liga modos econômicos e, por último, reduz o tamanho; o nome do arquivo mostra a qualidade que saiu.

## Como escrever o prompt

1. Cena e pessoa, do jeito que aparecem na foto.
2. Um movimento simples e um movimento de câmera.
3. Luz e clima.
4. `Audio:` com os sons que você quer. Sem fala: `No speech`. Com fala, escreva a frase entre aspas e diga o idioma.
5. O que não pode mudar: `His face, gi patches and belt remain exactly as in the first frame.`

Faça em `rascunho`, ache uma versão boa, copie a `seed` do `.json` e gere em `alta`. A versão em alta pode variar um pouco.
Confira sempre rosto, faixa, textos e logotipos: modelos de vídeo podem alterá-los. Lutas são melhores com gravação real.

## Problemas

- **Falta memória**: feche outros aplicativos, reduza `duracao`, use `rascunho`.
- **Falhou**: o log completo está em `saidas/<pedido>/_trabalho/`.
- **Modelo incompleto**: rode `./video instalar` de novo; o download continua.

Pipeline: [ltx-2-mlx](https://github.com/dgrauet/ltx-2-mlx), commit `fb838fbd`. Pesos: licença LTX-2 da Lightricks; leia antes de uso comercial.
