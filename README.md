# profitanalyzers-publicar

Arquivos de mídia dos posts do Instagram @profitanalyzers, hospedados aqui só para a API do Instagram baixar na hora de publicar.
Cada arquivo entra aqui somente depois do ok do dono no post.

## TikTok pelo Buffer (`buffer_tiktok.py`)

Os cortes em `midia/tiktok/` vão para o TikTok pelo Buffer (plano grátis). A chave fica na variável `BUFFER_API_KEY`, nunca no código.

- `python3 buffer_tiktok.py --listar`: organização e canais.
- `python3 buffer_tiktok.py --rascunho corte1`: cria um rascunho no Buffer (não agenda nem publica).
- `python3 buffer_tiktok.py --apagar <id>`: apaga um post ou rascunho do Buffer.
- `python3 buffer_tiktok.py --agendar`: agenda os posts de `tiktok.json`. Só roda com `"agendar_liberado": true`, que se liga depois do ok do dono nas datas. Recusa horário no passado e registra cada post em `tiktok-agendados.json` para nunca duplicar.

## TikTok + YouTube Shorts pelo Buffer (`buffer_agendar.py`)

Desde 2026-12-29 todo vídeo vai para as duas redes. A fila nova é `agenda.json` (cada post com `"redes": ["tiktok", "youtube"]` e, para o YouTube, `"titulo"` de até 100 caracteres). O `buffer_tiktok.py` continua igual e é usado por baixo.

- `python buffer_agendar.py --listar`: canais e quantos posts estão agendados (limite do plano grátis: 10 no total).
- `python buffer_agendar.py --simular [id]`: mostra o que seria mandado em cada rede, se a mídia já está na Pages e a conta do limite. Não manda nada.
- `python buffer_agendar.py --rascunho <id> --rede youtube`: um rascunho no Buffer (status `draft`, não publica e não conta no limite).
- `python buffer_agendar.py --apagar <id-do-buffer>`: apaga um post ou rascunho.
- `python buffer_agendar.py --agendar`: agenda tudo do `agenda.json`. Só com `"agendar_liberado": true` (ok do dono no lote). Confere tudo antes de criar: título, horário com fuso, mídia na Pages e o limite de 10 (se passar, não agenda nada). Registra em `agendados.json` (`<id>|<rede>`) e respeita o `tiktok-agendados.json` antigo.
- YouTube sai como Short, categoria 27 (Education), público, não é para crianças, avisa inscritos e marca IA conforme `"ia"`. Para mudar num post: `"youtube": {"categoria": "28", "privacidade": "unlisted", "para_criancas": false}`.

**Como desligar:** apague o post agendado na fila do Buffer (ou `--apagar <id>`), ou desconecte o TikTok ou o YouTube no Buffer (Channels). O acesso do Buffer ao YouTube também pode ser cortado na conta Google: Segurança › Apps de terceiros. O acesso do Buffer ao TikTok também pode ser cortado no app do TikTok: Configurações › Segurança › Apps.
