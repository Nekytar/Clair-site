# Site da Clair

Site de verdade para configurar a Clair (bot do Discord do Gabriel):
perfil (nome, foto, banner, bio, status, atividade), funções liga/desliga,
quem pode falar com ela e moderação. A Clair continua na Discloud, ligada
direto — ela lê as configurações deste site em `GET /api/config`.

Feito em Python puro (só biblioteca padrão), sem instalar nada.

## Publicar no Render (grátis), passo a passo

1. Crie uma conta grátis em https://render.com (dá para entrar com o GitHub).
2. Suba esta pasta (`clair-site`) para um repositório no GitHub.
3. No Render, clique em **New +** → **Blueprint** e escolha esse repositório.
   O arquivo `render.yaml` já configura tudo no plano **Free**.
4. Quando ele pedir as variáveis, preencha:
   - `SITE_PASSWORD`: a senha que você vai usar para entrar no site.
   - `CLAIR_TOKEN`: um segredo inventado por você (letras e números).
     É esse mesmo valor que vai nas variáveis da Clair na Discloud,
     para ela poder ler a configuração. Não mostre para ninguém.
5. Clique em **Apply** e espere o deploy terminar. O endereço fica
   parecido com `https://clair-site.onrender.com`.
6. Abra o endereço, entre com a senha, mude o que quiser e clique em **Salvar**.
   A Clair pega as mudanças sozinha em poucos minutos.

## Avisos do plano grátis

- Se ninguém abrir o site por 15 minutos, ele dorme. A primeira abertura
  depois disso demora cerca de 1 minuto para acordar. Isso **não** afeta a
  Clair, que mora na Discloud.
- A configuração fica salva no servidor do site. Se o Render reiniciar o
  serviço, o `config.json` pode voltar ao padrão — nesse caso é só abrir o
  site e salvar de novo.

## Rodar no computador (teste)

```bash
SITE_PASSWORD=umasenha CLAIR_TOKEN=umtoken PORT=10000 python3 app.py
```

Depois abra http://localhost:10000 no navegador.
