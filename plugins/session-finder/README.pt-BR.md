# session-finder

Acha **qualquer sessão do Claude Code, de qualquer projeto, por palavras da conversa e uma data aproximada**. Um navegador de terminal com dois painéis, no espírito do Midnight Commander, lista todas as sessões por dia, mostra tudo o que os arquivos locais dizem sobre a sessão selecionada, deixa você ler a conversa e a retoma com `claude --resume`. O Claude pode fazer a mesma busca por você e responder com o comando para retomar.

- **Versão:** veja o [CHANGELOG](CHANGELOG.md) · **Requer:** `python3` 3.9 ou mais novo (só a biblioteca padrão, `curses` e `sqlite3`), macOS ou Linux. Sem rede.
- **Idiomas:** a skill é em inglês; o navegador e as mensagens da CLI são em inglês por padrão e em pt-BR quando pedido (`--lang pt-BR` ou `CAPYBARA_LANG=pt-BR`); a documentação é em inglês ([README.md](README.md)) com esta versão em português.

## Por quê

O que você lembra de uma sessão antiga é parte do que foi dito e mais ou menos quando, não o id, o diretório ou o título. O seletor do próprio Claude Code (`/resume`, `claude --resume`) funciona por diretório, busca nos títulos e não lista as sessões iniciadas com `claude -p` ou pelo SDK. O session-finder busca no texto da conversa de todas as sessões de todos os projetos de uma vez.

## Instalação

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install session-finder@capybara-toolbox
```

Reinicie o Claude Code. A partir daí, pedir ao Claude (*"acha a sessão onde falamos de X"*) já funciona. O navegador é um programa de terminal em tela cheia, então roda num terminal comum, não dentro do Claude Code; peça ao Claude para instalá-lo (*"instala o navegador de sessões"*) ou rode o script você mesmo:

```bash
python3 -I <a pasta skills/session-finder/scripts do plugin>/session_finder.py install
```

O `install` copia o script para `<pasta de config do claude>/session-finder/session_finder.py` (a pasta do próprio plugin muda a cada atualização) e escreve o lançador `~/.local/bin/session-finder` (`--bin-dir PASTA` para outra pasta). Se essa pasta não estiver no seu `PATH`, ele imprime a linha para pôr no perfil do seu shell, por exemplo `export PATH=/home/voce/.local/bin:"$PATH"`. Um arquivo no caminho do lançador que não foi escrito pelo session-finder nunca é substituído (saída `2`). Depois de atualizar o plugin, rode `install` de novo: o `status` avisa quando a cópia é mais velha que o plugin.

Sem o sistema de plugins, rode `./install.sh session-finder` de um clone e depois `python3 -I ~/.claude/skills/session-finder/scripts/session_finder.py install`.

## Uso

Peça ao Claude em linguagem natural (*"qual sessão mexeu no CPI semana passada?"*), chame `/session-finder:session-finder` ou abra o navegador num terminal:

```bash
session-finder                        # o navegador
session-finder --query 'cpi @nov'     # o navegador, com uma busca já digitada
```

O mesmo script tem comandos que imprimem em vez disso (com o lançador instalado, `session-finder <comando>`):

```bash
S=plugins/session-finder/skills/session-finder/scripts/session_finder.py
python3 -I $S search cpi status @nov            # data, repositório e título de cada sessão, depois o trecho
python3 -I $S search cpi --json --limit 5       # o mesmo em JSON (o que a skill lê)
python3 -I $S search '"status history"'         # uma frase: o shell precisa deixar as aspas duplas
python3 -I $S search migrate --order relevance  # a melhor ocorrência primeiro em vez da mais recente
python3 -I $S show 95cdaf47                     # todos os campos de uma sessão (um UUID ou um prefixo de 8 ou mais)
python3 -I $S index                             # atualiza o índice agora (--rebuild: do zero)
python3 -I $S status                            # o lançador, a cópia instalada e o índice
```

Todo comando aceita `--lang en|pt-BR` e `--claude-dir PASTA` (padrão: `CLAUDE_CONFIG_DIR`, senão `~/.claude`); uma pasta que não existe é um erro de uso para o navegador, `search`, `show`, `index` e `install`, e nunca é criada. O `search` devolve 20 sessões, a não ser que `--limit N` diga outra coisa, e `--all` inclui as ocultas (abaixo).

### A tela

```text
/ cpi status @nov                          │ Detalhe
-- qua 26/11 ──────────────────────────────│ Titulo       CPI status history (nome dado por voce)
 14:02  api  CPI status history  ●         │ Id           95cdaf47-…
    …only user and the CPI returns the…    │ Ativa        sim, pid 4242, interactive, em ~/projects/api
-- seg 17/11 ──────────────────────────────│ Diretorio    ~/projects/api
 09:40  web  Integrations returned         │ Branch       fix-cpi-status
    …integracoes que sao devolvidas…       │ Periodo      2026-11-26 14:02 -> 2026-11-26 16:40 (2h 38m)
                                           │ Prompts      23
                                                                       2 sessoes  por data
```

- **À esquerda, a lista:** todas as sessões, da mais recente para a mais antiga, sob um cabeçalho para cada dia, sem limite de quantidade. Uma linha traz a hora, o repositório (a última parte do diretório), o título e as marcas; durante uma busca, uma segunda linha mostra o melhor trecho com a ocorrência destacada. Com palavras na busca, a sessão fica no dia e na hora da mensagem que casou, então uma sessão retomada depois continua sendo achada pelo mês da conversa.
- **Marcas:** `●` aberta agora, `sdk` iniciada pelo SDK, `↪` continuada em outra sessão, `✝` o diretório dela não existe mais, `⌫` conhecida só pelo histórico de prompts.
- **À direita, o detalhe:** todo campo que os arquivos locais guardam: o título e de onde ele veio (seu `/rename`, o nome do agente, o título gerado ou o primeiro prompt), o id, se está aberta agora (sim, com o pid, o tipo, o diretório e desde quando; não; ou desconhecido quando o processo dela não pode ser conferido), o diretório e os outros diretórios visitados, a branch, a primeira e a última atividade com a duração, a nota de handoff da sessão (abaixo), prompts, respostas, subagentes, a versão do Claude Code, a origem, o modo de permissão, o custo e as linhas alteradas, os arquivos editados, os pull requests, os artefatos publicados, a sessão em que ela continuou, as ferramentas usadas, o primeiro e o último prompt.
- **A nota de handoff:** quando a sessão gravou uma nota com o handoff do housekeeping (a ferramenta imprimiu `nota gravada em <caminho>`, em inglês `note saved to <caminho>`, na conversa dela), o detalhe mostra o nome do arquivo da nota, a linha `Status` e os itens da seção "O que foi feito" (em inglês "What was done"), até 12. Com várias notas, mostra a mais recente que ainda existe e diz quantas são mais antigas; uma nota apagada aparece como inexistente. A nota só é lida, no caminho que a transcrição registrou.
- **A linha de status:** o progresso da indexação, avisos, o número de sessões e a ordem; a linha abaixo dela lista as teclas principais.
- Abaixo de 80x24 só um painel é desenhado, na largura toda, e o `Tab` alterna entre eles. As cores usam as oito básicas do terminal e `NO_COLOR` as desliga.

### Teclas

| Na lista | |
| --- | --- |
| `↑` `↓` `j` `k`, `PgUp` `PgDn`, `Home` `End` | move (no painel de detalhe, rola o painel) |
| `/` | edita a busca; a lista acompanha depois de uma pausa curta, `Enter` busca na hora, `Esc` ou `Tab` sai da linha, `Ctrl-U` a apaga |
| `Enter` ou `F3` | lê a conversa |
| `F5` ou `r` | retoma a sessão |
| `y` | copia o comando para retomar (`cd -- <dir> && claude --resume <id>`) |
| `F2` | ordena por data ou por relevância |
| `a` | mostra ou esconde as sessões ocultas: as vazias (só um título) e as sessões em segundo plano rodando agora |
| `Tab` | alterna entre a lista e o painel de detalhe |
| `q` (fora da linha de busca) ou `F10` | sai |

| Na conversa | |
| --- | --- |
| `↑` `↓` `j` `k`, `PgUp` `PgDn` | move |
| `g` `G` (ou `Home` `End`) | início, fim |
| `n` `N` | próxima e anterior ocorrência |
| `/` | busca dentro da conversa (`Enter` aplica, `Esc` cancela) |
| `Enter` ou `F3` | abre ou fecha uma chamada de ferramenta (a entrada e o começo do resultado) |
| `t` | mostra ou esconde o raciocínio do Claude |
| `F5` ou `r` | retoma a sessão |
| `q`, `Esc` ou `F10` | volta para a lista, com a mesma seleção |

A conversa abre na mensagem que casou, com as palavras da busca destacadas. Cada mensagem tem um cabeçalho (`Voce`, `Claude`), as chamadas de ferramenta ficam dobradas em uma linha e o raciocínio fica escondido até o `t`. Num diálogo, `←` `→` ou `Tab` escolhem um botão, `Enter` confirma e `Esc` ou `q` cancela.

### Retomar

O `F5` sai do navegador, entra no diretório da sessão e se substitui por `claude --resume <id>`: o terminal vira a sessão do Claude e, quando ela termina, você volta ao seu shell. Ele pergunta antes quando:

- **a sessão está aberta agora** em outro lugar (pid, diretório, desde quando): Cancelar, Fork (`--fork-session`, uma sessão nova a partir desta) ou Retomar assim mesmo. A mesma pergunta aparece quando a sessão está registrada como aberta mas não dá para conferir o processo dela;
- **o diretório dela não existe mais:** Cancelar ou retomar a partir do diretório onde você abriu o navegador, que passa a aplicar as configurações e os hooks desse diretório;
- **o `claude` não está no seu `PATH`:** o comando é mostrado e copiado para a área de transferência, e nada roda.

Uma sessão conhecida só pelo histórico de prompts não tem transcrição e não pode ser retomada nem lida.

### A linguagem de busca

| Forma | Significado |
| --- | --- |
| `cpi status` | cada palavra em algum lugar da sessão, não necessariamente na mesma mensagem; maiúsculas e acentos não importam (`integracao` acha `integração`) e cada palavra também vale como prefixo |
| `"status history"` | a frase |
| uma palavra sem ocorrência | ampliada para palavras parecidas do índice (uma letra de diferença, duas a partir de 8 letras, palavras de 4 letras ou mais); o painel de detalhe mostra `tambem: <palavras>` |
| `repo:api` | o diretório ou a pasta de projeto da sessão contém `api` |
| `branch:fix-cpi` | uma das branches da sessão contém `fix-cpi` |
| `is:running`, `is:sdk`, `has:pr` | aberta agora, iniciada pelo SDK, tem pull request |

**Datas** começam com `@`, em inglês ou em português; com palavras, a mensagem que casou precisa cair no intervalo, e com uma data sozinha a atividade da sessão precisa cruzar o intervalo. Só a última data da busca conta, e o dia vem antes do mês nos dois idiomas.

| Data | Significado |
| --- | --- |
| `@today`, `@hoje`, `@yesterday`, `@ontem` | aquele dia |
| `@7d`, `@2w`, `@3m` | os últimos 7 dias, 2 semanas, 3 meses de 30 dias, até agora |
| `@nov`, `@november`, `@novembro`, `@2026-11` | um mês; sem ano, o mais recente que já começou |
| `@26/11`, `@26/11/2026`, `@2026-11-26` | um dia; sem ano, o mais recente que já começou |
| `@10/11..20/11`, `@nov..jan`, `@2026-10..2026-11` | do começo do primeiro ao fim do segundo; um intervalo escrito de trás para frente não é data, exceto dois meses ou dias sem ano que atravessam o Ano-Novo (`@nov..jan`, `@20/12..10/01`) |

Uma data que não dá para ler é avisada (`data invalida: @31/02`) e ignorada. O `F2` (ou `--order relevance`) põe primeiro as sessões cuja mensagem casou com mais palavras, depois as mais bem ranqueadas.

### Códigos de saída

| Comando | 0 | 1 | 2 |
| --- | --- | --- | --- |
| o navegador (130 depois de `Ctrl-C`) | saiu, ou retomou | a sessão não pôde ser retomada (o comando e o motivo são impressos) | sem terminal, ou erro de uso |
| `search` | achou sessões | não achou nada | erro de uso, ou o índice ou uma pasta não pode ser lido ou escrito |
| `show` | achou | nenhuma sessão com esse id | ambíguo (as chaves são listadas), ou erro de uso |
| `index` | pronto | outro session-finder está atualizando o índice | erro de uso, ou o índice ou uma pasta não pode ser lido ou escrito |
| `status` | o lançador e a cópia estão instalados e em dia (uma pasta do lançador fora do `PATH` só gera um conselho) | o lançador ou a cópia não existe, não é do session-finder, não tem versão legível, ou a cópia é mais velha que o plugin | um erro |
| `install`, `uninstall`, `purge` | pronto | | um erro, ou um arquivo alheio no caminho do lançador |

## O que é indexado, e onde

- **O índice** é `<pasta de config do claude>/session-finder/index.sqlite` (pasta `0700`, arquivo `0600`), um por pasta de configuração do Claude. **Ele guarda uma cópia do texto das suas conversas**, inclusive segredos que você colou, por isso fica privado e local. O `purge` o apaga; qualquer execução o refaz.
- **O que entra:** cada prompt que você digitou, cada texto que o Claude respondeu e cada chamada de ferramenta como uma linha com o nome e um resumo curto da entrada (o comando Bash, o caminho do arquivo), porque comandos ficam na memória. **Não entram:** raciocínio, resultados de ferramentas, anexos, registros meta e transcrições de subagentes. Os prompts de `<pasta de config do claude>/history.jsonl` cuja sessão não tem mais transcrição também entram, como sessões só do histórico; uma linha de modo bash ali (`!comando`) entra como linha de ferramenta.
- **Atualização:** toda execução olha as transcrições antes. Um arquivo que só cresceu é lido a partir de onde a indexação parou; um que foi reescrito é lido de novo; um que o Claude Code apagou sai do índice, então o índice nunca sobrevive às transcrições. Uma linha ainda sendo escrita fica para a próxima execução. O navegador abre na hora com o índice que tem e mostra `indexando N/M` enquanto se atualiza; a primeira execução indexa tudo. Duas instâncias ao mesmo tempo funcionam: uma atualiza, a outra lê (um `search` avisa então no stderr que outra está atualizando o índice).
- **Um índice danificado, ou de outra versão,** é refeito com um aviso, quer o dano apareça ao abrir, quer depois, numa atualização ou numa busca; um dano achado de novo na mesma execução é um erro.
- O session-finder nunca escreve nos dados do Claude Code, nunca abre `sessions/*.key` nem um socket e nunca usa a rede. Tudo o que uma transcrição diz é tratado como dado: caracteres de controle e bidirecionais são trocados antes de aparecer na tela ou no JSON, e os tamanhos têm limite.
- **O que chega ao Claude** pela skill é o `search --json`: por sessão o título, o id, o diretório, a branch, a última atividade, se está aberta, o comando para retomar e um trecho de no máximo 200 caracteres do seu prompt ou da resposta do Claude. O trecho só vem de um prompt ou de uma resposta, nunca de uma linha de ferramenta (um comando, um caminho, uma linha `!` de modo bash do histórico de prompts): quando só uma dessas casou, ele é `null` e o Claude sugere abrir a sessão no navegador. A skill nunca roda o `show` nem a saída de texto.

## Limites

- **Só transcrições locais.** Sessões do claude.ai ou da nuvem não aparecem, e uma sessão cuja transcrição o Claude Code apagou só é conhecida pelos prompts no `history.jsonl`, quando eles existem.
- **O formato das transcrições é interno e não documentado.** Ele foi conferido com o Claude Code 2.1.334; registros desconhecidos são ignorados e um campo que não é achado fica de fora, então uma versão mais nova pode mostrar menos até este plugin ser atualizado.
- **Sem FTS5** no SQLite do seu Python, a busca funciona por varredura simples: mais lenta, a relevância só conta as palavras que casaram, erros de digitação não são ampliados, e a linha de status avisa.
- **Dois Pythons que discordam sobre o FTS5** (o SQLite de um tem, o do outro não) e usam a mesma pasta de configuração do Claude refazem o índice um do outro a cada troca: rode o session-finder com um só deles.
- **Fora da 0.1.0:** linhas expansíveis no painel de detalhe (os arquivos, commits e prompts de uma sessão, e abrir uma nota de handoff) e o `F4` para abrir um arquivo no seu editor. A conversa é montada inteira quando abre, então uma sessão muito longa demora um pouco; cada mensagem é cortada em 20.000 caracteres. Conversas de subagentes não abrem.
- **Um lançador atende uma pasta de configuração do Claude.** Rodar `install` com outro `CLAUDE_CONFIG_DIR` aponta o lançador para a cópia dessa pasta; `--claude-dir PASTA` lê qualquer pasta.
- A área de transferência precisa de `pbcopy`, `wl-copy` ou `xclip`; sem nenhum deles, o `y` mostra o comando. Windows não é suportado (não tem `curses`).

## Desinstalação

```bash
session-finder uninstall            # o lançador (só um que o session-finder escreveu) e a cópia
session-finder uninstall --purge    # o mesmo, e o índice
```

Depois, `/plugin uninstall session-finder@capybara-toolbox` dentro do Claude Code. Os dados do próprio Claude Code nunca são tocados.

## Desenvolvimento

```bash
python3 -m unittest discover -s plugins/session-finder/tests   # nenhum claude, ps ou exec de verdade roda
python3 plugins/session-finder/tools/sync.py --check           # versão, manifesto, changelog
```

A camada `curses` é conferida à mão num terminal de verdade (temas claro e escuro, 80x24 e largo), como o JavaScript do painel do ar-board.

### Testar a partir de um clone

No iTerm2 ou no Terminal.app, não dentro do Claude Code (o navegador ocupa a tela toda):

```bash
S=plugins/session-finder/skills/session-finder/scripts/session_finder.py
python3 -I $S                    # o navegador direto do clone; a primeira execução indexa tudo
python3 -I $S install            # depois, `session-finder` de qualquer pasta
session-finder status
claude --plugin-dir plugins/session-finder   # a skill, antes de o plugin estar no catálogo
```

O que conferir à mão antes de uma versão:

- **Busca:** `/`, algumas palavras de que você lembra e uma data aproximada (`cpi status @nov`); a lista acompanha a digitação, `F2` troca a ordem.
- **Leitura:** `Enter` abre a conversa no trecho encontrado; `n`/`N`, `t`, `Enter` numa chamada de ferramenta, `q` volta para a mesma seleção.
- **Retomar:** `F5` sai do navegador e inicia `claude --resume` na pasta da própria sessão; numa sessão aberta em outro lugar, pergunta antes. `y` copia o comando.
- **A tela:** um tema claro e um escuro, uma janela pequena (80x24) e uma larga; nada se sobrepõe nem quebra.
- **Uma sessão longa:** abra a maior transcrição (`ls -S ~/.claude/projects/*/*.jsonl | head -1`; o nome do arquivo é o id da sessão, e `show <id>` dá o título para buscar) e veja quanto tempo leva.

Depois, `session-finder uninstall --purge` remove o lançador, a cópia e o índice.
