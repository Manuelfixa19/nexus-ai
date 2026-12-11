# NEXUS AI — app Android

APK do NEXUS AI: um WebView do site hospedado
(`https://nexus-ai-gjbp.onrender.com`), com os recursos que o navegador
sozinho não dá no celular.

## O que o app faz

- Abre o NEXUS AI em tela cheia, com tema escuro e splash screen.
- **Anexos**: seletor de arquivos com múltipla escolha e opção de tirar foto.
- **Câmera e microfone**: pede as permissões e libera para o site
  (`getUserMedia`).
- **Downloads**: salva em `Download/NEXUS`, inclusive os arquivos gerados por
  `blob:` (exportar conversa e baixar senha), que o WebView normalmente ignora.
- **Links externos** (`target="_blank"`, GitHub, OpenRouter etc.) abrem no
  navegador.
- **Cold start do Render**: enquanto o servidor gratuito acorda, o app tenta de
  novo sozinho (até 8 vezes) e mostra "Acordando o servidor…". Se não der, aparece
  uma tela de erro com "Tentar novamente".
- Botão voltar navega no histórico do site e fecha o app quando não há mais
  histórico.

## Compilar

Precisa do toolchain do Termux (`aapt`, `javac`, `d8`, `zipalign`, `apksigner`,
`keytool`) e do `android34.jar` nesta pasta.

```bash
cd ~/ai-termux/apk
cp ~/papo-app/android34.jar ./android34.jar   # só na primeira vez
bash build.sh
```

O APK sai em `build/NEXUS-AI.apk`.

Para copiar para o celular e instalar:

```bash
cp build/NEXUS-AI.apk /sdcard/Download/NEXUS-AI.apk
```

Depois abra o arquivo no gerenciador de arquivos e permita "instalar apps
desconhecidos" para o app que estiver abrindo o APK.

## Trocar a URL do site

A URL fica em `java/com/yask/nexus/MainActivity.java`:

```java
private static final String HOME_HOST = "nexus-ai-gjbp.onrender.com";
```

Altere o host e recompile. O app considera o próprio host e subdomínios
`*.onrender.com` como internos; o resto abre no navegador.

## Assinatura

O `build.sh` cria `nexus.keystore` na primeira compilação (senha
`nexus12345`, alias `nexus`). Guarde esse arquivo: atualizações do app precisam
ser assinadas com a mesma chave. Se ele for perdido, é preciso desinstalar o app
antigo antes de instalar o novo.

## Estrutura

```
apk/
├── AndroidManifest.xml
├── build.sh
├── make_icon.py          # gera os ícones a partir do logo do site
├── java/com/yask/nexus/
│   ├── MainActivity.java
│   └── NexusFileProvider.java
└── res/
    ├── drawable-*/ic_launcher.png
    ├── drawable-nodpi/nexus_logo.png
    └── values/styles.xml
```
