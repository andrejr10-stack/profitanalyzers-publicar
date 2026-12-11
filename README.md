# profitanalyzers-publicar

Arquivos de mídia dos posts do Instagram @profitanalyzers, hospedados aqui só para a API do Instagram baixar na hora de publicar.
Cada arquivo entra aqui somente depois do ok do dono no post.

## TikTok pelo Buffer (`buffer_tiktok.py`)

Os cortes em `midia/tiktok/` vão para o TikTok pelo Buffer (plano grátis). A chave fica na variável `BUFFER_API_KEY`, nunca no código.

- `python3 buffer_tiktok.py --listar`: organização e canais.
- `python3 buffer_tiktok.py --rascunho corte1`: cria um rascunho no Buffer (não agenda nem publica).
- `python3 buffer_tiktok.py --apagar <id>`: apaga um post ou rascunho do Buffer.
- `python3 buffer_tiktok.py --agendar`: agenda os posts de `tiktok.json`. Só roda com `"agendar_liberado": true`, que se liga depois do ok do dono nas datas. Recusa horário no passado e registra cada post em `tiktok-agendados.json` para nunca duplicar.

**Como desligar:** apague o post agendado na fila do Buffer (ou `--apagar <id>`), ou desconecte o TikTok no Buffer (Channels). O acesso do Buffer ao TikTok também pode ser cortado no app do TikTok: Configurações › Segurança › Apps.
