<p align="center">
  <img src="assets/banner.svg" alt="Capybara Toolbox: skills e plugins calmos e competentes para o Claude Code" width="100%">
</p>

<p align="center">
  <a href="https://github.com/dvwinck/capybara-toolbox/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/dvwinck/capybara-toolbox/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licença: MIT" src="https://img.shields.io/badge/licen%C3%A7a-MIT-6E9E5B.svg"></a>
  <img alt="Python: somente biblioteca padrão" src="https://img.shields.io/badge/python-s%C3%B3%20stdlib-C8553D.svg">
  <a href="README.md"><img alt="Read in English" src="https://img.shields.io/badge/read%20in-english-E8A33D.svg"></a>
</p>

# Capybara Toolbox

Uma coleção pequena e cuidadosa de skills e plugins para o [Claude Code](https://claude.com/claude-code). Cada plugin é autocontido, testado, sem dependências quando possível e instalável com dois comandos pelo marketplace de plugins.

## O que tem aqui

| Plugin | O que faz | Mudanças |
| --- | --- | --- |
| [**ar-board**](plugins/ar-board/README.pt-BR.md) | Painel local de aprovar/rejeitar. O agente propõe N opções, você julga uma a uma com o teclado (`A` aprova, `R` rejeita, `M` talvez) e comenta; depois o agente age só sobre o que você aprovou e guarda suas preferências para as próximas rodadas. Os painéis podem usar palavras e cores próprias para as três escolhas (por exemplo Apagar / Manter / Depois) e pedir um segundo toque em cards arriscados. Inclui também o question-board, um formulário para uma rodada de perguntas independentes. | [CHANGELOG](plugins/ar-board/CHANGELOG.md) |
| [**publish-check**](plugins/publish-check/README.pt-BR.md) | Varredura somente leitura de um repositório git, árvore e histórico completo, atrás de links de conversa do Claude, caminhos da sua máquina, e-mails e nomes internos seus, para rodar logo antes de algo ficar público. Não é um scanner de segredos. | [CHANGELOG](plugins/publish-check/CHANGELOG.md) |
| [**tidy-board**](plugins/tidy-board/README.pt-BR.md) | Branches, worktrees e stashes obsoletos do git como cards em um painel local. Cada card mostra a prova de que já foi mesclado; você escolhe apagar, manter ou depois; um `apply` separado reconfere cada item aprovado antes de apagar, e o que existe em um lugar só ganha backup antes. | [CHANGELOG](plugins/tidy-board/CHANGELOG.md) |
| [**housekeeping**](plugins/housekeeping/README.pt-BR.md) | Ferramentas pequenas que mantêm um repositório e uma sessão de trabalho honestos sem mexer nos seus arquivos versionados. O doc-truth confere se o que seus documentos markdown dizem existe (caminhos citados, links e âncoras, paridade de títulos EN/PT-BR, versões e lista de plugins contra os manifestos); o handoff escreve uma nota de fim de sessão com os fatos do git e as citações conferidos, e dá à sessão um nome que a resume; o todo-sweep faz a triagem de comentários TODO e FIXME, do mais antigo ao mais novo, num painel local; o tweet resume a sessão atual em 280 caracteres, sempre escritos pelo Haiku. | [CHANGELOG](plugins/housekeeping/CHANGELOG.md) |
| [**header-footer**](plugins/header-footer/README.pt-BR.md) | Uma linha de header no topo de cada resposta do Claude (hora, data, branch e mais), calculada por um hook para nunca ser chutada, e um footer configurável na status line (tokens da sessão, limites do plano, relógio, branch, modelo, contexto). Um arquivo de configuração e um comando para ligar ou desligar cada parte ou escolher seus campos. | [CHANGELOG](plugins/header-footer/CHANGELOG.md) |
| [**tab-keeper**](plugins/tab-keeper/README.pt-BR.md) | As janelas, abas e painéis do iTerm2 salvos com a sessão do Claude que roda em cada um, e reabertos depois com cada sessão retomada no seu painel. Depois de um travamento ou de um reinício, reabre as sessões do Claude cujo painel sumiu, a partir de um registro que os hooks mantêm. Nada abre antes de você ver o plano. Só macOS com iTerm2. | [CHANGELOG](plugins/tab-keeper/CHANGELOG.md) |
| [**session-finder**](plugins/session-finder/README.pt-BR.md) | Um navegador de terminal com dois painéis, no espírito do Midnight Commander, que acha qualquer sessão do Claude Code por palavras da conversa e uma data aproximada, mostra seus metadados, deixa você lê-la e a retoma com `claude --resume`. O Claude pode fazer a mesma busca e responder com o comando para retomar. O índice fica local, na sua pasta de configuração do Claude. | [CHANGELOG](plugins/session-finder/CHANGELOG.md) |

## Instalação

Dentro do Claude Code:

```text
/plugin marketplace add dvwinck/capybara-toolbox
/plugin install ar-board@capybara-toolbox
/plugin install publish-check@capybara-toolbox
/plugin install tidy-board@capybara-toolbox
/plugin install housekeeping@capybara-toolbox
/plugin install header-footer@capybara-toolbox
/plugin install tab-keeper@capybara-toolbox
/plugin install session-finder@capybara-toolbox
```

Instale só os plugins que quiser, reinicie o Claude Code e peça em linguagem natural ou chame a skill pelo nome:

| Plugin | Peça ao Claude | Ou chame |
| --- | --- | --- |
| ar-board | *"me dê 10 melhorias para este repositório num AR board"* | `/ar-board:ar-board`, `/ar-board:question-board` |
| publish-check | *"varre este repositório atrás de vazamentos antes de eu publicar"* | `/publish-check:publish-check` |
| tidy-board | *"limpa meus branches velhos"* | `/tidy-board:tidy-board` |
| housekeeping | *"confere os docs"*, *"faz o handoff"*, *"faz a triagem dos TODOs"*, *"resume a sessão num tweet"* | `/housekeeping:doc-truth`, `/housekeeping:handoff`, `/housekeeping:todo-sweep`, `/housekeeping:tweet` |
| header-footer | *"põe a branch no header"*, *"liga o footer"* | `/header-footer:header-footer` |
| tab-keeper | *"salva minhas abas"*, *"o iTerm fechou, reabre minhas sessões"* | `/tab-keeper:tab-keeper` |
| session-finder | *"acha a sessão onde falamos de X"*, *"instala o navegador de sessões"* | `/session-finder:session-finder`; o navegador: `session-finder` num terminal |

<details>
<summary>Outras formas de instalar</summary>

**A partir de um clone local** (sem acesso ao GitHub):

```bash
git clone https://github.com/dvwinck/capybara-toolbox.git
```

```text
/plugin marketplace add ./capybara-toolbox
/plugin install ar-board@capybara-toolbox
```

**Sem o sistema de plugins** — copia as skills do plugin para `~/.claude/skills`:

```bash
./install.sh --list            # plugins disponíveis
./install.sh ar-board          # instala ou atualiza
./install.sh ar-board --uninstall
```

**Variante de arquivo único** — [`plugins/ar-board/dist/ar-board-single-file.SKILL.md`](plugins/ar-board/dist/ar-board-single-file.SKILL.md) é um `SKILL.md` autocontido, com o script do servidor embutido (ele instala o script em `~/.claude/ar-board/` no primeiro uso), para ambientes que aceitam um `SKILL.md` avulso. A instalação pelo plugin, acima, é a forma suportada.

> **Escolha uma forma só.** Instalar pelo marketplace *e* pelo `install.sh` deixa duas cópias da mesma skill (`/ar-board:ar-board` e `/ar-board`). Desinstale uma delas (`claude plugin uninstall ar-board@capybara-toolbox` ou `./install.sh ar-board --uninstall`).

</details>

## Estrutura do repositório

```text
.
├── .claude-plugin/marketplace.json   # o catálogo (nome: capybara-toolbox)
├── plugins/
│   ├── ar-board/                     # cada plugin é autocontido
│   ├── publish-check/
│   ├── housekeeping/
│   ├── header-footer/                # também traz um hook (hooks/hooks.json)
│   ├── tab-keeper/                   # também traz hooks; fala com o iTerm2 pelo osascript
│   ├── session-finder/               # um navegador curses e um índice SQLite FTS5
│   └── tidy-board/                   # embute uma cópia gerada do motor do ar-board
│       ├── .claude-plugin/plugin.json
│       ├── skills/tidy-board/        # SKILL.md, scripts/, examples/
│       ├── tests/  tools/
│       └── CHANGELOG.md
├── tools/marketplace.py              # mantém o catálogo em sincronia com os plugins
├── tests/                            # testes do catálogo
├── assets/                           # logo e banner (SVG)
└── install.sh                        # instalador manual
```

## Contribuir

Veja [CONTRIBUTING.md](CONTRIBUTING.md) (em inglês). Segurança: [SECURITY.md](SECURITY.md).

## Licença

[MIT](LICENSE) © 2026 Diogo Winck
