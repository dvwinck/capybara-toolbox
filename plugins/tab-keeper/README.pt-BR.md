# tab-keeper

Salva as **janelas, abas e painéis do iTerm2 com a sessão do Claude Code que roda em cada um**, e reabre tudo depois com cada sessão retomada no seu painel. Se o iTerm2 travar ou o Mac reiniciar, reabre as sessões do Claude cujo painel sumiu, mesmo que você nunca tenha tirado um snapshot.

- **Versão:** veja o [CHANGELOG](CHANGELOG.md) · **Requer:** macOS, iTerm2 e `python3` (só a biblioteca padrão). Os hooks rodam em qualquer lugar e não fazem nada fora do iTerm2.
- **Idiomas:** a skill é em inglês; as mensagens da CLI são em inglês por padrão e em pt-BR quando pedido (`--lang pt-BR` ou `CAPYBARA_LANG=pt-BR`); a documentação é em inglês ([README.md](README.md)) com esta versão em português.

## Por quê

Com muitas abas, cada uma com uma sessão do Claude numa tarefa diferente, um travamento ou um reinício joga fora o mapa de qual sessão estava onde. O iTerm2 sabe guardar a geometria das janelas e restaura o que estava na tela, mas não sabe qual sessão do Claude rodava em cada painel. Aí você volta para o `claude --resume` e uma lista de centenas de sessões.

## Instalação

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install tab-keeper@capybara-toolbox
```

Reinicie o Claude Code. O plugin registra dois hooks sozinho (`SessionStart` e `SessionEnd`). Sessões que já estavam abertas só entram no registro quando reiniciarem, mas um snapshot ainda acha a maioria delas pelo título da aba.

Sem o sistema de plugins, rode `./install.sh tab-keeper` a partir de um clone e acrescente os dois hooks ao `settings.json`, apontando para o script copiado:

```json
"hooks": {
  "SessionStart": [{ "hooks": [{ "type": "command", "command": "python3 -I ~/.claude/skills/tab-keeper/scripts/tab_keeper.py hook start", "timeout": 5 }] }],
  "SessionEnd": [{ "hooks": [{ "type": "command", "command": "python3 -I ~/.claude/skills/tab-keeper/scripts/tab_keeper.py hook end", "timeout": 5 }] }]
}
```

## Uso

Peça ao Claude em linguagem natural (*"salva minhas abas"*, *"o iTerm fechou, reabre minhas sessões"*), chame `/tab-keeper:tab-keeper` ou rode o script:

```bash
S=plugins/tab-keeper/skills/tab-keeper/scripts/tab_keeper.py
python3 -I $S status --lang pt-BR                 # iTerm2, registro, snapshots, o que está errado
python3 -I $S snapshot --name sexta               # salva todas as janelas, abas e painéis agora
python3 -I $S list                                # os snapshots e as sessões do Claude para recuperar
python3 -I $S restore sexta                       # mostra o plano, não abre nada
python3 -I $S restore sexta --yes                 # abre
python3 -I $S recover --yes                       # reabre as sessões do Claude cujo painel sumiu
python3 -I $S restore --only 1.2 --yes            # só a aba 2 da janela 1, números do plano
python3 -I $S forget --orphans                    # para de oferecer sessões cujo painel sumiu
```

Um plano fica assim:

```text
Plano a partir de 2026-11-12_155303_sexta:
Janela 1
  Aba 1.1
    1.1.1  ~/projects/api  claude --resume 0ec28b5d-7417-4df2-88da-4d3ee816a6a9  "Planejamento da sprint"
    1.1.2  ~/projects/api
          rodava: npm (nao sera reiniciado)
Os splits sao aproximados: o iTerm2 nao informa ao AppleScript como os paineis estao dispostos.
Nada foi aberto. Rode de novo com --yes para abrir 1 janela(s), 1 aba(s) e 2 painel(is).
```

## Como funciona

- **O registro.** No `SessionStart`, o hook lê o `ITERM_SESSION_ID`, que o iTerm2 define em cada painel e o Claude Code herda, e grava `<claude config dir>/tab-keeper/live/<pane id>.json` com o id da sessão do Claude e o diretório dela. No `SessionEnd`, um fim deliberado (`/exit`, `/clear`, logout) apaga o arquivo; qualquer outro fim (o painel ou o iTerm2 fechando) o mantém, marcado como encerrado. As entradas cujo painel não existe mais são o que o `recover` oferece. Uma sessão retomada em outro painel leva a entrada junto, e entradas sem atualização há 30 dias são removidas.
- **Snapshots.** O `snapshot` pergunta ao iTerm2, via AppleScript (`osascript`), por cada janela, aba e painel: diretório, perfil, tamanho e o programa em primeiro plano (só o nome: uma linha de comando pode carregar uma senha, então nunca é salva). Cada painel é cruzado com o registro, depois com um `claude --resume <id>` na linha de comando e, por último, com o transcript daquele projeto cujo título atual é o título da aba, senão com um que já teve esse título (um título gravado de fora da sessão, como o `handoff write --title` do housekeeping, muda o transcript e não a aba aberta). Esse último é um palpite, e o plano avisa. Os snapshots ficam em `<claude config dir>/tab-keeper/snapshots/`.
- **Restauração.** O plano aparece primeiro e nada abre sem `--yes`. Depois, cada janela salva vira uma janela nova, na posição salva, com suas abas e splits. Cada painel recebe `cd <dir>`, mais `claude --resume <id>` onde o Claude rodava. Caminhos e ids chegam ao AppleScript como argumentos, nunca como texto do script, e chegam ao shell por `shlex.quote`; o id de sessão precisa ser um UUID, e um diretório com aspas, barra invertida ou caractere de controle no nome não recebe `cd` (alguns shells, como o fish, o leriam de outro jeito).

## Limites

- **O layout dos splits é aproximado.** O AppleScript lista os painéis de uma aba, mas não como eles estão divididos. Por isso o tab-keeper mantém quantidade, ordem e diretórios e deduz o arranjo pelos tamanhos (lado a lado, empilhados ou em grade).
- **Outros programas não são reiniciados.** Um servidor ou um `tail -f` que estava rodando aparece no plano, pelo nome do programa, para você iniciar à mão.
- **Uma sessão do Claude iniciada antes de o hook estar ativo** só é encontrada pelo título da aba. Uma aba ainda chamada "Claude Code" não tem título para comparar.
- **Só iTerm2 no macOS.** Terminal.app, sessões do tmux e outros terminais não são suportados.

## Desenvolvimento

```bash
python3 -m unittest discover -s plugins/tab-keeper/tests   # o osascript é simulado; roda em qualquer sistema
python3 plugins/tab-keeper/tools/sync.py --check           # versão, manifesto, changelog
```
