# NEXUS AI — assistente no Termux

Chat com IA (OpenRouter) que funciona no terminal **e** no navegador, com
ferramentas para agir no próprio celular.

## Rodar

### Chat no terminal
```bash
cd ~/ai-termux
python chat.py
```

Comandos do chat:
- `/sair` — encerra
- `/limpar` — limpa o histórico
- `/modelo [nome]` — mostra ou troca o modelo
- `/ferramentas` — lista as ferramentas
- `/pasta [caminho]` — mostra ou troca a pasta de trabalho
- `/ajuda` — ajuda

### Site
```bash
cd ~/ai-termux
bash rodar-site.sh
```
Abra no navegador: **http://127.0.0.1:8080**

### Instalar dependências (só na primeira vez)
```bash
bash instalar.sh
```

### Rodar fora do Termux (PC, servidor, VPS)

O site é só Python + Flask, roda em qualquer Linux/macOS/Windows com Python 3:

```bash
pip install -r requirements.txt   # ou: bash instalar.sh
export OPENROUTER_KEY=sua-chave
python web/server.py
```

Acesse `http://127.0.0.1:8080`. Nesse caso, nas **Configurações**:

- **Pasta de trabalho** — informe a pasta que a IA pode usar (ex.: `/home/voce/projetos`);
- **Acesso ao armazenamento** — ligue para permitir ler/escrever fora dela;
  desligado, as ferramentas de arquivo ficam restritas à pasta de trabalho.

No Termux, para liberar o `/sdcard`, rode uma vez: `termux-setup-storage`.

## Ferramentas do agente

| Ferramenta | O que faz |
|---|---|
| `shell` | executa um comando no Termux |
| `ls` | lista um diretório |
| `read` | lê um arquivo (com `offset`/`limit`) |
| `write` | cria ou sobrescreve arquivo |
| `edit` | substitui um trecho exato de um arquivo |
| `grep` | procura texto/regex nos arquivos |
| `find` | procura arquivos por padrão glob |
| `mkdir` | cria pasta |
| `cp` | copia arquivo/pasta |
| `mv` | move/renomeia |
| `rm` | remove (com proteção contra caminhos críticos) |
| `fetch` | baixa o conteúdo de uma URL |
| `info` | mostra informações do ambiente |

No **terminal**, ações que alteram o sistema pedem confirmação (`s/N`).
No **site**, o modo é escolhido em Configurações:
- **Desligadas** — só conversa;
- **Somente leitura** — ler, listar, buscar, acessar URL;
- **Completas** — também escreve e executa (use com consciência).

## Configurações do site

Botão de engrenagem (ou `Ctrl+,`). São três abas:

- **Conta**: conta conectada, sua chave OpenRouter, código de conexão e a
  ferramenta `nexus`;
- **Aparelho**: status da ponte do Termux, modos (desligado/leitura/completo),
  permissão de armazenamento e atalhos de pastas;
- **IA**: seletor de modelo e, em **Avançado**, temperatura, máximo de tokens,
  prompt do sistema, tema e ferramentas.

Detalhes:
- **Temas**: Hacker, Neon, Violeta, Gelo, AMOLED e Claro;
- **Modelo**: seletor com busca e filtros (Todos, Grátis, Aceita imagem, Pagos);
- **Temperatura**, **máximo de tokens** e **prompt do sistema**;
- **Ferramentas**: desligadas / somente leitura / completas;
- **Pasta de trabalho**: onde a IA começa a trabalhar (vazio = pasta do projeto);
- **Acesso ao armazenamento**: libera ler/escrever fora da pasta de trabalho;
- **Locais do dispositivo**: atalhos para Home do Termux, `/sdcard`, Home do
  Debian e sistema inteiro (`/`), além do painel com o que está disponível
  (root, Termux:API, pkg/apt, ADB);
- **Ativar acesso total**: configura pasta `/`, acesso ao armazenamento e
  ferramentas completas de uma vez (pede confirmação).

As configurações são salvas em `settings.json` e aplicadas na hora.
O histórico do chat e o tema ficam salvos no navegador.

No **celular**, as configurações abrem como uma gaveta deslizante e o seletor
de modelos ocupa a tela, com busca por nome/provedor. A lista mostra no máximo
80 resultados por vez (botão "Mostrar mais") para não travar o aparelho, e os
campos usam fonte 16px para o navegador não dar zoom ao tocar.

Extras da interface: copiar resposta, regerar, exportar conversa em Markdown,
sugestões clicáveis, indicador de ferramentas usadas e layout responsivo.

## Conversa dinâmica (site)

- **Resposta em tempo real**: o texto aparece enquanto a IA escreve, sem esperar
  a resposta inteira.
- **Parar geração**: durante a resposta o botão de enviar vira **parar**; o que já
  foi escrito fica salvo com a marca `(interrompido)`.
- **Várias conversas**: cada conversa tem título automático e fica salva no
  navegador. No computador a lista fica na lateral; no celular, no botão de
  menu (☰) do topo.
- **Regerar** tenta a última resposta de novo; **Copiar** copia o texto.
- **Blocos de código** têm botão próprio de copiar.
- **Ir para o fim**: se você rolar para cima durante a resposta, aparece um
  botão para voltar ao final (com aviso de novidade).
- **Imagens** podem ser ampliadas com um toque (lightbox).
- **Surpreenda-me**: botão na tela inicial que sugere uma ideia aleatória.
- **Ditar por voz**: quando o navegador suporta (Chrome no Android), aparece um
  microfone para falar a mensagem em vez de digitar. O ditado só funciona em
  **HTTPS** ou em **localhost/127.0.0.1** — aberto pelo IP da rede (http://192.168...)
  o próprio navegador bloqueia o microfone. Se o botão não aparecer, o navegador
  não oferece reconhecimento de voz.
- **Modo voz**: botão de alto-falante ao lado do microfone. Ligado, a IA **lê as
  respostas em voz alta** (TTS em pt-BR), **abre o microfone** quando termina de
  falar e **envia sozinha** o que você falou — dá para conversar sem tocar na tela.
  Desligue tocando no botão de novo (ou pare a fala enviando uma mensagem). Também
  exige HTTPS/localhost.

O histórico fica em `localStorage`; nada é enviado para outro lugar além da
OpenRouter.

## Login no site (opcional)

Ligado com `NEXUS_AUTH=1` e `NEXUS_SECRET`, o site pede uma senha antes de
liberar o chat:

- **Criar conta** → **Gerar senha** cria uma senha numérica única de 20 dígitos;
- a senha pode ser **copiada** ou **baixada** em `.txt`;
- nas próximas visitas, use a mesma senha (a sessão dura 30 dias);
- **Sair da conta** fica na aba **Conta** das Configurações.
- A ferramenta `nexus` também cria a conta e já abre o site logado.

As Configurações agora têm três abas: **Conta** (conta, chave e ferramenta),
**Aparelho** (ponte do Termux e armazenamento) e **IA** (modelo; o resto fica
em *Avançado*).

Não há e-mail nem recuperação: sem a senha (ou o arquivo baixado), não dá para
entrar de novo. Trocar o `NEXUS_SECRET` invalida todas as senhas já emitidas.

## Sua própria chave OpenRouter

No site hospedado, cada conta usa **a própria chave** da OpenRouter — a chave
do dono não é usada para outras pessoas. Sem chave conectada, o chat fica
bloqueado e a tela avisa.

No Termux, a ferramenta `nexus` faz o caminho completo: pergunta se você tem
conta na OpenRouter (se não tiver, mostra o link para criar), valida sua
chave de verdade, cria sua conta no site e entrega a senha já com a chave
conectada:

```bash
curl -fsSL https://nexus-ai-gjbp.onrender.com/install.sh | bash
nexus
```

Também dá para colar a chave direto no site, em **Configurações → Conta**.
A chave fica criptografada apenas na sua sessão.

As preferências de IA (modelo, temperatura, limite de tokens e prompt) também
são salvas **por conta**: o que você escolher em **Configurações → IA** não
muda para as outras pessoas. As conversas ficam no navegador, separadas por
conta; o servidor não guarda histórico.

## GitHub e Vercel (o token é de cada conta)

Em **Configurações → Conta → Integrações**, cada pessoa pode conectar os
**próprios tokens** (opcional):

- **GitHub**: criar repositório, listar, ler e gravar arquivos na conta dela.
- **Vercel**: publicar um site na conta dela. O deploy padrão envia a pasta
  de trabalho da conta; com `source=github`, publica direto de um repositório
  do próprio usuário.

O token é validado no ato, fica **criptografado apenas no cookie da sessão**
e nunca é gravado em disco, log ou devolvido para a tela. Ao sair da conta,
ele desaparece. Nenhuma ferramenta usa token, repositório, chave ou aparelho
do dono do site: sem integração conectada, a IA pede para a pessoa conectar a
dela em vez de tentar outro caminho.

No site hospedado, cada conta também tem a **sua própria pasta de trabalho**
no servidor (`workspace/conta-<id>`), para uma conta não ver os arquivos da
outra.

## Celular no site hospedado (ponte)

O site na nuvem não acessa o `/sdcard` sozinho. Quem faz a ponte é o Termux,
abrindo uma conexão de saída para o site. Cada conta tem o seu próprio token —
não existe mais chave global do dono.

Fluxo:

1. Crie a conta com `nexus` — a ferramenta já guarda o token em
   `~/.nexus-ponte.env`.
2. No celular, rode:

   ```bash
   nexus --armazenamento   # aceite a permissão do Android (uma vez)
   nexus --celular         # ligue a ponte e deixe a janela aberta
   ```

3. No site, **Configurações → Aparelho** mostra o status. Modos:
   - **Completo** (padrão): cria, altera e executa — e **cada comando pede sua
     confirmação** no site antes de rodar;
   - **Leitura**: só lista e lê arquivos, bateria, Wi-Fi e clipboard.
4. A pasta da IA é `/sdcard/NEXUS`. Tudo o que você pedir para criar é salvo
   aí dentro; se pedir uma pasta, ela é criada dentro de `/sdcard/NEXUS`.
5. Fechou o Termux? A ponte cai, o topo volta a mostrar `site`. As leituras
   continuam no servidor, mas para criar ou alterar arquivos no celular a
   ponte precisa estar ligada; o site avisa em vez de dizer que criou.

Se precisar renovar o token: `nexus --celular --novo`.
Para ver o estado: `nexus --status`. Para lembrar a senha: `nexus --entrar`.

## Arquivos

```
ai-termux/
├── chat.py            # chat do terminal
├── agent_tools.py     # ferramentas + loop do agente (compartilhado)
├── web/
│   ├── index.html     # interface (temas + configurações)
│   └── server.py      # API Flask
├── settings.json      # configurações do site
├── .env               # chave e modelo
├── instalar.sh        # instala dependências
├── rodar-site.sh      # inicia o site
└── test_projeto.py    # testes automáticos
```

## Testes

```bash
python test_projeto.py
```
Valida compilação, ferramentas, sintaxe do JavaScript e o servidor/API
(inclusive o agente usando ferramenta de verdade e o chat em streaming).

## Segurança

- Sua chave da OpenRouter fica no `.env` — não compartilhe esse arquivo.
- No modo **Completas**, a IA pode executar comandos e alterar arquivos.
  Prefira **Somente leitura** no dia a dia.
- Com **Acesso ao armazenamento** desligado, as ferramentas de arquivo
  (`ls`, `read`, `write`, `edit`, `grep`, `find`, `cp`, `mv`, `rm`) ficam
  restritas à pasta de trabalho. O `shell` continua obedecendo só ao modo de
  ferramentas — se quiser isolamento total, use **Somente leitura**.
- **Ativar acesso total** dá à IA o mesmo alcance do usuário do Termux
  (arquivos, shell, instalação de pacotes), sem root. Use com consciência.
- Rode o site apenas em rede local/confiável.

## Trocando de modelo (e custos)

Em **Configurações → IA** a lista vem direto da OpenRouter e mostra:
- modelos **grátis** (marcados com `grátis`);
- preço por milhão de tokens de entrada dos modelos pagos.

Use **Testar modelo** para confirmar se ele responde com a sua chave antes de usar
(mostra tempo de resposta, custo do teste e um trecho da resposta).

Observações importantes:
- Modelos pagos consomem crédito da sua conta OpenRouter (valores por token).
- Modelos `:free` não gastam crédito, mas têm limite de uso e podem responder
  `429` (temporariamente ocupados).
- Modelos de raciocínio podem gastar os tokens "pensando"; se a resposta vier
  vazia, aumente o **máximo de tokens**.
- IDs antigos podem sair do catálogo (ex.: `anthropic/claude-3.5-sonnet`);
  escolha sempre pela lista atual do painel.

## Anexos (imagens e arquivos)

No campo de mensagem use o **clipe** (ou arraste e solte, ou cole com Ctrl+V):
- **Imagens** (PNG, JPG, GIF, WEBP): o modelo "vê" a imagem.
- **Arquivos de texto** (txt, md, py, js, json, csv, html, sh, etc.): o conteúdo
  é enviado junto com a sua pergunta.

Limites: até **4 anexos** por mensagem, **8 MB** por imagem e **20 MB** no total.
Arquivos de texto são limitados a 120 mil caracteres.

Importante: imagens só funcionam em **modelos com visão** (ex.: GPT-4o mini,
Claude, Gemini). A lista de modelos mostra "aceita imagem" e o site avisa se o
modelo atual não aceita. Use **Testar modelo** para confirmar.

Por privacidade e tamanho, depois de recarregar a página o histórico mostra
apenas o nome/tamanho dos anexos (as imagens não ficam salvas no navegador).
