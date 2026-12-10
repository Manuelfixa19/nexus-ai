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

## 4. O que muda no modo hospedado

- As ferramentas ficam no máximo em **somente leitura** (`ls`, `read`, `grep`,
  `find`, `fetch`, `info`) — ninguém consegue ligar shell/escrita pelo painel.
- **Acesso ao armazenamento** fica sempre desligado: os arquivos ficam presos em
  `/app/workspace`.
- O `shell` do agente não roda, então nada de comandos no servidor.
- O painel de configurações continua funcionando para modelo, temperatura,
  tokens e prompt (salvos em `settings.json`, efêmero).

## 5. Segurança (site aberto)

Como você optou por não usar senha, **qualquer pessoa com a URL** pode conversar
e gastar créditos da sua chave. Recomendações:

- Use um modelo `:free` ou coloque limite de crédito na OpenRouter.
- Acompanhe o uso em https://openrouter.ai/activity.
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
