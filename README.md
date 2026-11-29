# Editor Inteligente de Testemunhos

Programa desktop que recebe o **vídeo bruto** de um testemunho e um **vídeo de referência**, analisa os dois
e monta automaticamente uma primeira edição no estilo da referência — sem inventar falas.

## Testar grátis, sem instalar nada (Google Colab)

[![Abrir no Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kauanaraujo698-code/editor-testemunhos/blob/main/Editor_Testemunhos_Colab.ipynb)

Clique no botão, entre com sua conta Google, vá em **Ambiente de execução → Executar tudo** e abra o link
`https://….gradio.live` que aparece no fim. A interface web tem os mesmos recursos de edição (exceto a timeline
gráfica e as prévias instantâneas, que são da versão desktop).

Versão web local: `pip install gradio && python3 web_app.py` → http://localhost:7860

## Instalação (versão desktop)

```bash
sudo apt install ffmpeg libgles2 libegl1   # FFmpeg 6+ (com rubberband) e libs do MediaPipe
pip install -r requirements.txt
```

Na primeira transcrição o modelo Whisper (`small`, ~480 MB) é baixado do Hugging Face e fica em cache.
Os modelos de rosto e de pessoa do MediaPipe (~0,5 MB) são baixados na primeira vez em que você usa
desfoque de rosto, troca de fundo ou luz no rosto (`~/EditorTestemunhos/modelos/`).

## Uso

Interface:
```bash
python3 main.py
```
Fluxo: **Novo projeto** (bruto + referência) → **1 · Analisar** → **2 · Gerar edição** → revisar na timeline →
**3 · Prévia** (540p rápida) → **4 · Exportar**.

Linha de comando:
```bash
python3 -m testemunho.cli bruto.mp4 referencia.mp4 -o saida.mp4 --formato 9:16 --duracao 60
```

Trilhas: coloque músicas **livres de direitos** em `~/EditorTestemunhos/musicas/`. Sem biblioteca, o programa
gera uma trilha ambiente original (pad + piano, progressão I–V–vi–IV). Projetos ficam em `~/EditorTestemunhos/projetos/`.

Claude (opcional): defina `ANTHROPIC_API_KEY` e marque "Refinar análise com Claude API". São no máximo 2 chamadas
por projeto (narrativa em lote + estilo da referência com 6 quadros), com resultado em cache.
Modelo configurável por `TESTEMUNHO_CLAUDE_MODEL`.

## Como funciona

| Etapa | Módulo | Local / IA |
|---|---|---|
| Transcrição com tempo por palavra | `transcribe.py` (faster-whisper, int8 CPU) | local |
| Frases, fases (antes/virada/depois/chamada), nota, impacto, repetições, muletas, sugestões de imagem de apoio | `narrative.py` | local (+ Claude opcional) |
| Referência: cortes/min, duração de plano, fades, fusões, movimento, cor (média/desvio RGB, saturação, temperatura), posição do texto na tela, trilha contínua e BPM | `reference.py` | local (+ Claude opcional p/ tipografia e narrativa) |
| Seleção e montagem: gancho inicial, arco narrativo garantido, ordem cronológica, cortes em pausas entre palavras, alternância de enquadramento (sem jump cut), push-in lento em momentos emocionais, transições entre blocos | `planner.py` | local |
| Legendas ASS sincronizadas por palavra, quebras naturais, destaque de palavras-chave | `subtitles.py` | local |
| Render: correção de cor (transferência limitada), vinheta, limpeza de voz (HPF, denoise, EQ, compressor), xfade/fade, trilha com ducking (sidechain), efeitos sonoros sutis, loudness −14 LUFS, 9:16/16:9, 1080p (1440p/2160p quando a origem suporta) | `render.py` | FFmpeg |
| Interface: 3 players, timeline por fase, aprovar/rejeitar, mover, ajustar entrada/saída/zoom/transição, editar legenda, adicionar trechos, ajustes de trilha/cor/legenda | `gui.py` (PySide6) | local |

## Imagem, marca e encerramento

| Recurso | Onde | Como |
|---|---|---|
| Iluminação: estilos (Natural, Quente cinematográfico, Dramático, Suave e luminoso, Frio noturno), exposição automática, exposição, contraste, temperatura, sombras, realces | aba **Imagem & Voz** | filtros FFmpeg |
| Luz no rosto (reluz suave e quente no rosto detectado) | aba **Imagem & Voz** | MediaPipe + numpy |
| Fundo: desfocar, trocar por imagem, cor sólida (segmentação por IA) ou chroma key | aba **Imagem & Voz** | MediaPipe / OpenCV |
| Desfocar rosto (pixelização + desfoque, com rastreamento e busca de rostos pequenos) | aba **Imagem & Voz** | MediaPipe |
| Voz alterada: tom em semitons, timbre natural ou anônimo; botão "perfil anônimo" | aba **Imagem & Voz** | FFmpeg rubberband |
| Logo com posição, tamanho e opacidade (área segura para Reels/TikTok) | aba **Marca & Final** | overlay FFmpeg |
| Dias de propósito (Domingo do Reencontro com Deus, Santa Ceia dos Filhos, Domingo da Honra) com textos editáveis | aba **Marca & Final** | — |
| Imagens do propósito/igreja: inserção automática pelo assunto da fala (nome do arquivo) ou manual por plano, em tela cheia ou janela; imagem com proporção diferente aparece inteira sobre fundo desfocado | aba **Marca & Final** / editor do plano | FFmpeg |
| Cartela final: logo, título, chamada, endereço, dia e horários, sobre imagem ou último quadro desfocado, com animação | aba **Marca & Final** | FFmpeg drawtext |
| Pré-visualização instantânea de quadro e da cartela; desfazer/refazer (Ctrl+Z / Ctrl+Shift+Z), Espaço (play), Delete, Ctrl+P (prévia), Ctrl+E (exportar) | interface | — |

Os efeitos de IA processam somente os trechos usados na edição e, no 9:16, somente a área recortada do quadro.
Horários e endereço nunca são preenchidos automaticamente: o programa só usa o que você digitar.
Use apenas logos e imagens que você tem autorização para usar.

Testes rápidos: `python3 tests/test_core.py`.
