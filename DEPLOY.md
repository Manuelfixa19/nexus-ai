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
| `OPENROUTER_KEY` | — | **Obrigatória.** Sua chave da OpenRouter. |
| `OPENROUTER_MODEL` | `deepseek/deepseek-chat` | Modelo inicial (trocável no site). |
| `NEXUS_HOSTED` | `1` no Dockerfile | Ativa as travas do modo hospedado. |
| `NEXUS_MAX_TOOLS` | `read` | Teto de ferramentas: `off`, `read` ou `full`. |
| `NEXUS_WORKDIR` | `/app/workspace` | Pasta sandbox das ferramentas de arquivo. |
| `NEXUS_PASSWORD` | vazio | Se definida, exige senha (HTTP Basic) no site inteiro. |
| `NEXUS_AUTH` | `1` no `render.yaml` | Liga o login por conta (criar conta + senha numérica). |
| `NEXUS_SECRET` | — | **Obrigatória com o login.** Assina as senhas e as sessões; sem ela, tudo é perdido a cada reinício. |

## 4. O que muda no modo hospedado

- As ferramentas ficam no máximo em **somente leitura** (`ls`, `read`, `grep`,
  `find`, `fetch`, `info`) — ninguém consegue ligar shell/escrita pelo painel.
- **Acesso ao armazenamento** fica sempre desligado: os arquivos ficam presos em
  `/app/workspace`.
- O `shell` do agente não roda, então nada de comandos no servidor.
- O painel de configurações continua funcionando para modelo, temperatura,
  tokens e prompt (salvos em `settings.json`, efêmero).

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
curl -fsSL https://raw.githubusercontent.com/Manuelfixa19/nexus-ai/main/instalar-nexus.sh | bash
nexus
```

- Opcional: `NEXUS_KEY_SECRET` separado do `NEXUS_SECRET` para criptografar
  as chaves. Trocar qualquer um dos dois invalida conexões já feitas.

## 4c. Ponte do celular (armazenamento e comandos)

O site no Render roda na nuvem e **não enxerga** o `/sdcard` do celular. Para
dar à IA o mesmo acesso que o Termux, rode uma ponte **dentro do Termux**:

```bash
pkg install python
pip install websocket-client requests
python ~/ponte_termux.py
```

A ponte abre uma conexão de saída (WebSocket) para
`wss://SEU-SITE.onrender.com/device`; não é preciso abrir porta no roteador.
Enquanto ela estiver rodando, o dono pode, em **Configurações → Celular**:

1. informar a **chave do dono** (`NEXUS_DEVICE_KEY`) uma vez por navegador;
2. escolher **Desligado**, **Leitura** ou **Completo**;
3. usar **Testar conexão**.

No modo **Completo**, as ferramentas (`ls`, `read`, `write`, `edit`, `shell`,
`grep`, `find`, `cp`, `mv`, `rm`) rodam no Android/Termux, em `/sdcard` e na
home. No modo **Leitura**, só consultas. Se a ponte cair, o site **não** usa o
sandbox do servidor no lugar: a ferramenta devolve erro.

Variáveis:

| Variável | Para que serve |
| --- | --- |
| `NEXUS_DEVICE_KEY` | Chave que o dono digita no site. Sem ela, a ponte fica indisponível. |
| `NEXUS_DEVICE_TOKEN` | Segredo que a ponte usa para conectar. Deve ser igual ao do `~/.nexus-ponte.env` no Termux. |

Segurança:

- Quem tiver a chave do dono vincula o aparelho à **própria conta**; quem não
  tiver continua no sandbox somente leitura.
- O token da ponte fica só no servidor e no Termux; nunca vá para o navegador.
- O celular precisa estar ligado, online e com o Termux rodando.
- Para parar o acesso, use **Desconectar celular** (ou desligue a ponte).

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
