# Hospedando o NEXUS AI no Render (grátis)

O site é Flask + streaming (SSE) + ferramentas de shell, então precisa de um
container/VM — não funciona em Vercel/Netlify/GitHub Pages. O Render no plano
**free** roda o `Dockerfile` deste projeto sem cartão.

> Importante: no plano free o serviço **dorme após ~15 min sem acesso** e o
> disco é **efêmero** (o `settings.json` volta ao padrão a cada deploy/restart).
> O primeiro acesso depois de dormir demora ~50 s.

## 1. Ter o código no GitHub

No Termux, dentro da pasta do projeto:

```bash
cd ~/ai-termux
git init
git add .
git commit -m "NEXUS AI pronto para deploy"
git branch -M main
```

Crie um repositório **vazio** no GitHub (sem README) e envie:

```bash
git remote add origin https://github.com/SEU_USUARIO/nexus-ai.git
git push -u origin main
```

O `.gitignore` já deixa `.env` e `settings.json` de fora — sua chave não vai
para o repositório.

## 2. Criar o serviço no Render

1. Crie uma conta em https://render.com (pode entrar com GitHub).
2. **New → Blueprint** e escolha o repositório `nexus-ai`.
   O Render lê o `render.yaml` e já cria o serviço com:
   - `NEXUS_HOSTED=1` (modo hospedado);
   - `NEXUS_MAX_TOOLS=read` (sem shell/escrita);
   - `OPENROUTER_KEY` pedida como segredo;
   - `OPENROUTER_MODEL=deepseek/deepseek-chat`.
3. Quando pedir, cole sua chave da OpenRouter.
4. Clique em **Apply** e espere o build (~2–3 min).
5. Abra a URL `https://nexus-ai-xxxx.onrender.com`.

Se preferir sem Blueprint: **New → Web Service → Docker**, escolha o repo,
deixe o Dockerfile padrão e adicione as variáveis acima em **Environment**.

### 2b. Deploy automático por API (script)

Se você criar uma **API key** em https://dashboard.render.com/u/settings#api-keys
e salvá-la no aparelho, o script cria o serviço sozinho:

```bash
mkdir -p ~/.config/nexus && chmod 700 ~/.config/nexus
read -rsp "Cole a API key do Render: " T \
  && printf '%s' "$T" > ~/.config/nexus/render_api_key \
  && chmod 600 ~/.config/nexus/render_api_key && unset T

cd ~/ai-termux
python deploy_render.py --check   # valida a key e mostra o workspace
python deploy_render.py           # cria o serviço (plano free, Docker)
python deploy_render.py --status  # mostra URL e estado
```

O script lê a `OPENROUTER_KEY` do `.env` local e a envia como variável secreta
do Render — a chave não aparece no terminal nem no chat.


## 3. Variáveis de ambiente

| Variável | Padrão | Para que serve |
|---|---|---|
| `OPENROUTER_KEY` | — | Opcional. No modo hospedado é **ignorada**: cada conta usa a própria chave. |
| `OPENROUTER_MODEL` | `deepseek/deepseek-chat` | Modelo inicial (trocável no site). |
| `NEXUS_HOSTED` | `1` no Dockerfile | Ativa as travas do modo hospedado. |
| `NEXUS_MAX_TOOLS` | `read` | Teto de ferramentas: `off`, `read` ou `full`. |
| `NEXUS_WORKDIR` | `/app/workspace` | Pasta base; no modo hospedado cada conta usa `conta-<id>` dentro dela. |
| `NEXUS_PASSWORD` | vazio | Se definida, exige senha (HTTP Basic) no site inteiro. |
| `NEXUS_AUTH` | `1` no `render.yaml` | Liga o login por conta (criar conta + senha numérica). |
| `NEXUS_SECRET` | — | **Obrigatória com o login.** Assina as senhas e as sessões; sem ela, tudo é perdido a cada reinício. |

## 4. O que muda no modo hospedado

- As ferramentas ficam no máximo em **somente leitura** (`ls`, `read`, `grep`,
  `find`, `fetch`, `info`) — ninguém consegue ligar shell/escrita pelo painel.
- **Acesso ao armazenamento** fica sempre desligado: os arquivos ficam presos na
  pasta da conta dentro de `/app/workspace`.
- O `shell` do agente não roda, então nada de comandos no servidor.
- O painel de configurações continua funcionando para modelo, temperatura,
  tokens e prompt (salvos em `settings-accounts.json`, por conta e efêmero).

## 4b. Login por conta (`NEXUS_AUTH=1`)

Com o login ligado, o site pede uma senha antes de liberar o chat:

- **Criar conta** → **Gerar senha**: o servidor emite uma senha numérica única
  de 20 dígitos (ex.: `1234-5678-9012-3456-7890`), assinada com `NEXUS_SECRET`;
- a pessoa pode **copiar** ou **baixar** a senha em `.txt`;
- nas próximas visitas, entra com essa senha; a sessão dura 30 dias;
- **Sair da conta** fica no rodapé das Configurações.

Detalhes:

- Não há e-mail nem recuperação: quem perder a senha perde o acesso (por isso o
  download). A sessão do navegador continua válida por 30 dias.
- As senhas são validadas por assinatura (HMAC), sem banco de dados: sobrevivem a
  reinícios e deploys **desde que `NEXUS_SECRET` não mude**.
- Trocar `NEXUS_SECRET` invalida todas as senhas e sessões emitidas antes.
- Qualquer visitante pode criar uma conta — é uma porta de entrada, não uma
  verificação de identidade.
- Sem sessão, as APIs respondem `401`; só `/api/health` e `/api/auth/*` são
  públicas.

## 4b2. Chave OpenRouter por conta

No modo hospedado, **a chave global `OPENROUTER_KEY` é ignorada**: ninguém usa
a chave do dono. Cada conta conecta a própria chave, que é validada na
OpenRouter (`GET /api/v1/key`) e guardada criptografada (AES-256-GCM) apenas
no cookie da sessão — sem banco e sem aparecer em logs.

- Sem chave conectada, o chat responde erro `no_key` e a tela mostra o aviso.
- Em outro navegador/celular, a pessoa entra com a senha e cola a chave de
  novo (ou importa o código de conexão salvo pela ferramenta).
- A ferramenta `nexus` (Termux) valida a chave, cria a conta e entrega a
  senha já com a chave conectada:

```bash
curl -fsSL https://nexus-ai-gjbp.onrender.com/install.sh | bash
nexus
```

- Opcional: `NEXUS_KEY_SECRET` separado do `NEXUS_SECRET` para criptografar
  as chaves. Trocar qualquer um dos dois invalida conexões já feitas.
- Modelo, temperatura, limite de tokens e prompt são salvos **por conta**;
  uma conta não vê nem altera as preferências de outra.

## 4b3. GitHub e Vercel por conta

Opcional. Em **Configurações → Conta → Integrações**, cada pessoa conecta o
**próprio token**:

- **GitHub** — criar repositório, listar, ler e gravar arquivos na conta dela.
- **Vercel** — publicar um site na conta dela (pasta da conta ou repositório
  GitHub do próprio usuário).

O token é validado na hora e guardado criptografado (AES-256-GCM) apenas no
cookie da sessão. Não vai para disco, log, `settings-accounts.json` ou resposta
da API. Nenhuma integração usa token, conta ou repositório do dono do site.
Sem token conectado, a ferramenta devolve erro pedindo para conectar o dela.

## 4c. Ponte do celular (armazenamento e comandos)

O site no Render roda na nuvem e **não enxerga** o `/sdcard` do celular. Para
dar à IA acesso ao aparelho, rode a ponte **dentro do Termux**. Cada conta tem
o seu próprio token — não existe mais chave global do dono.

Fluxo normal:

```bash
curl -fsSL https://nexus-ai-gjbp.onrender.com/install.sh | bash
nexus                    # cria a conta e salva o token da ponte
nexus --armazenamento    # aceite a permissão de /sdcard no Android (uma vez)
nexus --celular          # liga a ponte e deixa a janela aberta
```

A ponte abre uma conexão de saída (WebSocket) para
`wss://SEU-SITE.onrender.com/device`; não é preciso abrir porta no roteador.
No site, **Configurações → Aparelho** mostra o status e permite:

1. escolher **Desligado**, **Leitura** ou **Completo** (padrão);
2. **Testar conexão**;
3. **Pedir permissão de armazenamento** (roda `termux-setup-storage` no
   aparelho, via ponte);
4. **Desconectar** o aparelho.

No modo **Completo**, as ferramentas (`ls`, `read`, `write`, `edit`, `shell`,
`grep`, `find`, `cp`, `mv`, `rm`) rodam no Android/Termux, em `/sdcard` e na
home — e **cada comando que não é só leitura pede confirmação no site** antes
de rodar. No modo **Leitura**, só consultas. A pasta da IA é `/sdcard/NEXUS`;
tudo o que você pedir para criar é salvo aí dentro (em subpastas, quando pedir).

Se a ponte cair, o topo mostra `site`, as leituras continuam no servidor e o
site **avisa** que não pode gravar no celular (em vez de fingir que criou).

Variáveis:

| Variável | Para que serve |
| --- | --- |
| `NEXUS_SECRET` | Deriva o token de cada conta. Mantenha fixo para os tokens sobreviverem a reinícios. |
| `NEXUS_DEVICE_TOKEN` | Opcional, só para instalações locais sem login. A ponte por conta usa o token de `~/.nexus-ponte.env`. |
| `NEXUS_DEVICE_KEY` | Legado; não é mais necessário no fluxo por conta. |

Segurança:

- O token da ponte é derivado do `NEXUS_SECRET` e da conta; fica só no servidor
  e no Termux. A rota `/api/device/setup` só entrega o token para a própria
  conta logada.
- O celular precisa estar ligado, online e com o Termux rodando.
- Para parar o acesso, use **Desconectar** (ou feche o Termux).

## 5. Segurança

Com o login ligado, só quem tem uma senha entra. Ainda assim:

- A senha numérica é um segredo: quem tiver uma, entra. Não compartilhe.
- Use um modelo `:free` ou coloque limite de crédito na OpenRouter.
- Acompanhe o uso em https://openrouter.ai/activity.
- **Revogue a API key do Render** depois de configurar o serviço.
- Se quiser fechar ainda mais, defina `NEXUS_PASSWORD` (HTTP Basic) além do
  login por conta.
- Se quiser fechar depois, defina `NEXUS_PASSWORD` no Render e faça redeploy —
  o site passa a pedir usuário (qualquer) + essa senha.

## 6. Atualizar o site

```bash
cd ~/ai-termux
git add .
git commit -m "ajustes"
git push
```

O Render faz o deploy automático a cada push na `main`.

## 7. Testar o build localmente (opcional)

Precisa de Docker; no Termux normalmente não tem, então pule se for o caso:

```bash
cd ~/ai-termux
docker build -t nexus-ai .
docker run --rm -p 8080:8080 -e OPENROUTER_KEY=sua-chave nexus-ai
```

Abra http://127.0.0.1:8080.

## 8. Alternativas

- **Hugging Face Spaces (Docker)**: também grátis, mais RAM, mas URL pública e
  dorme após 48 h ociosas. Dá para subir os mesmos arquivos.
- **Railway**: ~US$ 5/mês, não dorme e tem volume persistente para o
  `settings.json`.
- **Oracle Cloud Always Free**: VM ARM 24/7, exige cartão e configuração manual.
