#!/usr/bin/env python3
"""Site de configuração da Clair — Python stdlib apenas.

Variáveis de ambiente:
  PORT           porta (Render usa 10000)
  SITE_PASSWORD  senha de login do site
  CLAIR_TOKEN    token que a Clair usa em GET /api/config (header X-Clair-Token)
  SECRET_KEY     chave para assinar o cookie de sessão (opcional)
"""
import base64
import gzip
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
EMOJIS_STATE_PATH = os.path.join(BASE_DIR, "emojis-estado.json")
PERFIL_ATUAL_PATH = os.path.join(BASE_DIR, "perfil-atual.json")
SERVIDORES_PATH = os.path.join(BASE_DIR, "servidores.json")
PORT = int(os.environ.get("PORT", "10000"))
SITE_PASSWORD = os.environ.get("SITE_PASSWORD", "")
CLAIR_TOKEN = os.environ.get("CLAIR_TOKEN", "")
SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB por imagem
MAX_BODY_BYTES = 9 * 1024 * 1024
VERSAO_SITE = "2027-01-01-servidores-v40"
# Gabriel não gostou da aba Emojis e pediu tirar por enquanto.
# False esconde só a aba: backend e catálogo continuam. O seletor
# de emoji do status na aba Perfil voltou em 2026-12-30 a pedido
# dele, estilo tabelinha do Discord (busca + grade, emojis comuns,
# dos servidores dela e públicos da internet), separado do texto.
MOSTRAR_EMOJIS_UI = False
BIO_MAX = 190  # limite da bio dela no site/Discord
# Salt fixo do hash da palavra secreta do dono (a Clair usa o mesmo).
PALAVRA_DONO_SALT = "clair-palavra-dono-v1:"


def hash_palavra_dono(texto):
    # Sem acento e sem pontuação nas pontas: a Clair compara do mesmo
    # jeito, então digitar com ou sem acento no DM reconhece igual.
    t = unicodedata.normalize("NFC", str(texto))
    t = " ".join(t.split()).lower().strip(" .!?,;:")
    t = "".join(c for c in unicodedata.normalize("NFD", t)
                if unicodedata.category(c) != "Mn")
    return hashlib.sha256((PALAVRA_DONO_SALT + t).encode()).hexdigest()

DEFAULT_CONFIG = {
    # Língua que a Clair fala (português é a materna/padrão dela) e
    # língua da interface deste site. Só "pt" ou "en".
    "idioma": "pt",
    "idioma_site": "pt",
    "perfil": {
        "nome": "Clair by sxsmi",
        "nome_exibicao": "",
        "bio": "",
        "status": "dnd",
        "atividade": "filha de sxsmi 😈",
        "emoji_status": "",
        "stream_url": "",
        "stream_texto": "",
        "foto_base64": "",
        "foto_mime": "",
        "banner_base64": "",
        "banner_mime": "",
    },
    "funcoes": {
        "ia": True,
        "moderacao": True,
        "voz_call": False,
        "responder_outros": True,
        "so_gabriel": False,
        "avisos_terceiros": True,
        "aviso_servidor_novo": True,
    },
    "autorizados": [],  # lista de {"id": "...", "nome": "..."}
    "palavra_dono_hash": "",  # só o hash; vazio = recurso desligado
    "moderacao": {
        "palavras_bloqueadas": [],
        "apagar_mensagem": True,
        "avisar_gabriel": True,
        "mute_minutos": [2, 3, 4, 5],
        "banir_na_vez": 5,
    },
    # AutoMod (aba própria, estilo painel de bot de moderação): cada
    # fiscalização tem liga/desliga e ação ("apagar", "avisar" ou
    # "apagar_avisar"). Tudo nasce DESLIGADO: Gabriel liga no site.
    "automod": {
        "palavras": {"ligado": False, "lista": [], "acao": "apagar_avisar"},
        "repetido": {"ligado": False, "vezes": 3, "segundos": 60,
                     "acao": "apagar_avisar"},
        "convites": {"ligado": False, "acao": "apagar_avisar"},
        "links": {"ligado": False, "permitidos": [], "acao": "apagar_avisar"},
        "maiusculas": {"ligado": False, "porcentagem": 70,
                       "acao": "apagar_avisar"},
        "excesso": {"ligado": False, "emojis": 10, "spoilers": 5,
                    "mencoes": 5, "acao": "apagar_avisar"},
        "zalgo": {"ligado": False, "acao": "apagar_avisar"},
        "antispam": {"ligado": False, "mensagens": 5, "segundos": 5,
                     "acao": "apagar_avisar"},
        # Escalada dos avisos: 0 = desligado (padrão seguro).
        "escalada": {"silenciar_apos": 0, "silenciar_minutos": 10,
                     "banir_apos": 0},
        "canais_isentos": [],   # nome ou ID do canal, um por linha
        "cargos_isentos": [],   # nome ou ID do cargo, um por linha
    },
    "bem_vindos": {
        "ligado": False,
        "canal": "",
        "titulo": "Bem-vindo(a), {membro}! 🖤",
        "mensagem": "Você entrou no {servidor}. Agora somos {quantidade} membros. Fica à vontade!",
        "cor": "#e11d2e",
        "rodape": "Clair • boas-vindas",
        "mostrar_foto": True,
        "estilo": "embed",
        "mensagem_texto": "💌 {membro} você é o {quantidade}º membro em {servidor}! 🎉",
        "cartao_fundo_base64": "",
        "cartao_fundo_mime": "",
        "cartao_texto_cima": "bem vindo",
        "cartao_texto_baixo": "Uma pessoinha acabou de entrar",
        "cartao_cor_texto": "#ffffff",
        "cartao_tamanho": "padrao",
        "cartao_foto_posicao": "esquerda",
        "cartao_foto_tamanho": 60,
        "cartao_foto_formato": "circulo",
        "cartao_borda_ligada": True,
        "cartao_borda_cor": "#e11d2e",
        "cartao_borda_grossura": 8,
        "dm_ligado": False,
        "dm_mensagem": "Oi, {membro}! Bem-vindo(a) ao {servidor} 🖤",
        "teste": {"id": 0, "canal": "", "quando": ""},
    },
    "emojis": {
        "canal": "comandos-bot",
        "pedido": {"id": 0, "acao": "canal", "tipo": "", "item_id": "",
                   "nome": "", "canal": "", "url": "", "codigo": "",
                   "quando": "", "pedido_id": ""},
    },
    "atualizado_em": "",
}


IDIOMAS_SITE = ("pt", "en")


def normalizar_idioma(valor):
    """Só português (padrão/materno) ou inglês; qualquer outra coisa
    (config antiga sem o campo, valor inválido) cai em português."""
    v = str(valor or "").strip().lower()
    return "en" if v in ("en", "english", "ingles", "inglês") else "pt"


# Tradução da interface do site (aba, título, rótulo, botão, dica).
# A chave é o texto em português como aparece na tela; o JS troca os
# textos exatos quando o idioma do site é inglês, sem mexer no que
# Gabriel digitou (bio, mensagens de boas-vindas etc.).
TRADUCOES_SITE = {
    "painel da filha de sxsmi": "sxsmi's daughter panel",
    "configuração dela, do seu jeito": "her settings, your way",
    "Senha": "Password",
    "Entrar": "Log in",
    "📝 Rascunho restaurado — continua de onde você parou. Aperta Salvar pra valer.":
        "📝 Draft restored — pick up where you left off. Tap Save to apply.",
    "👤 Perfil": "👤 Profile",
    "⚙️ Funções": "⚙️ Features",
    "⌨️ Comandos": "⌨️ Commands",
    "👋 Bem-vindos": "👋 Welcome",
    "💬 Quem pode falar": "💬 Who can talk",
    "🛡️ Moderação": "🛡️ Moderation",
    "🏰 Servidores": "🏰 Servers",
    "Servidores": "Servers",
    "Os servidores do Discord onde ela está agora.": "The Discord servers she is in right now.",
    "Perfil": "Profile",
    "Como ela aparece no Discord: nome, foto, banner, bio e status.":
        "How she appears on Discord: name, photo, banner, bio and status.",
    "Prévia — como fica no Discord": "Preview — how it looks on Discord",
    "Nome": "Name",
    "O nome que aparece pra todo mundo.": "The name everyone sees.",
    "Nome no servidor (display name)": "Server name (display name)",
    "É o apelido dela dentro do servidor My World Maiden — o nome grande que aparece lá. Bot não tem display name global no Discord, então esse nome vale só dentro do servidor. Deixa vazio pra tirar o apelido e mostrar só o nome de usuário abaixo.":
        "Her nickname inside the My World Maiden server — the big name shown there. Bots don't have a global display name on Discord, so this name only applies inside the server. Leave it empty to remove the nickname and show only the username below.",
    "Nome de usuário (name tag)": "Username (name tag)",
    "O nome único dela no Discord. O Discord limita trocas seguidas: se travar, ela espera 1 hora e tenta de novo sozinha. O número antigo no final (tipo #1525) é do Discord e não dá pra tirar — bot mantém esse número.":
        "Her unique Discord name. Discord limits frequent changes: if it locks, she waits 1 hour and tries again on her own. The old number at the end (like #1525) comes from Discord and can't be removed — bots keep that number.",
    "Foto e banner": "Photo and banner",
    "Escolhe a imagem, arrasta e dá zoom pra encaixar.":
        "Pick the image, drag and zoom to fit it.",
    "Foto de perfil": "Profile photo",
    "Escolhe a imagem e arrasta pra posicionar no círculo, com zoom no slider ou na pinça. Só o recorte final é enviado, bem leve. Deixe vazio para manter a foto atual.":
        "Pick the image and drag to position it in the circle, zooming with the slider or pinch. Only the final crop is sent, nice and light. Leave empty to keep the current photo.",
    "Zoom da foto": "Photo zoom",
    "Arrasta a imagem com o dedo pra encaixar no círculo.":
        "Drag the image with your finger to fit it in the circle.",
    "Banner": "Banner",
    "Mesma coisa: arrasta e dá zoom pra encaixar no retângulo largo. Deixe vazio para manter o banner atual.":
        "Same thing: drag and zoom to fit the wide rectangle. Leave empty to keep the current banner.",
    "Zoom do banner": "Banner zoom",
    "Arrasta a imagem com o dedo pra encaixar no retângulo.":
        "Drag the image with your finger to fit it in the rectangle.",
    "O textinho do perfil dela. Digita :nome: que o emoji aparece inteiro.":
        "Her little profile text. Type :name: and the emoji shows up whole.",
    "Aplicar fonte": "Apply font",
    "Fonte estilizada": "Stylized font",
    "Negrito": "Bold",
    "Itálico": "Italic",
    "Sublinhado": "Underline",
    "Riscado": "Strikethrough",
    "Código": "Code",
    "Spoiler (só bio)": "Spoiler (bio only)",
    "Citação (só bio)": "Quote (bio only)",
    "Título": "Heading",
    "Título (só bio)": "Heading (bio only)",
    "pequeno": "small",
    "Texto pequeno (só bio)": "Small text (bio only)",
    "𝒞𝓁𝒶𝒾𝓇 cursivo": "𝒞𝓁𝒶𝒾𝓇 cursive",
    "𝔈𝔩𝔞𝔦𝔯 gótico": "𝔈𝔩𝔞𝔦𝔯 gothic",
    "𝐂𝐥𝐚𝐢𝐫 negrito": "𝐂𝐥𝐚𝐢𝐫 bold",
    "𝐶𝑙𝑎𝑖𝑟 itálico": "𝐶𝑙𝑎𝑖𝑟 italic",
    "𝙲𝚕𝚊𝚒𝚛 mono": "𝙲𝚕𝚊𝚒𝚛 mono",
    "ᴄʟᴀɪʀ pequeno": "ᴄʟᴀɪʀ small",
    "Escreve aqui… digita :pepe: que o emoji aparece inteiro aqui dentro":
        "Write here… type :pepe: and the emoji shows up whole in here",
    "Seleciona um pedaço do texto e toca num botão pra formatar, ou escolhe uma fonte estilizada e toca em Aplicar fonte. Digita":
        "Select part of the text and tap a button to format it, or pick a stylized font and tap Apply font. Type",
    "(ex.: :pepe:) que o emoji aparece inteiro aqui dentro da caixa, em tempo real — dos servidores dela ou público, ela importa ao salvar. Na bio do Discord pegam negrito, itálico, sublinhado, riscado, código, spoiler, citação e texto pequeno; título pode aparecer como texto comum em alguns lugares.":
        "(e.g. :pepe:) and the emoji shows up whole inside the box, in real time — from her servers or public, she imports it when you save. In the Discord bio, bold, italic, underline, strikethrough, code, spoiler, quote and small text work; headings may show as plain text in some places.",
    "Status e atividade": "Status and activity",
    "A bolinha colorida e a frasezinha embaixo do nome.":
        "The colored dot and the little phrase under her name.",
    "Status": "Status",
    "🟢 Online": "🟢 Online",
    "🟡 Ausente": "🟡 Idle",
    "🔴 Não perturbe": "🔴 Do not disturb",
    "⚫ Invisível": "⚫ Invisible",
    "🟣 Transmitindo (Twitch)": "🟣 Streaming (Twitch)",
    "A bolinha colorida do lado da foto. Transmitindo deixa a bolinha roxa, igual live na Twitch.":
        "The colored dot next to her photo. Streaming turns the dot purple, like a Twitch live.",
    "Link da Twitch": "Twitch link",
    "Precisa ser link da Twitch de verdade, senão o Discord recusa a bolinha roxa.":
        "It has to be a real Twitch link, otherwise Discord refuses the purple dot.",
    "Texto da transmissão": "Stream text",
    "ex.: ao vivo com a Clair 🖤": "e.g. live with Clair 🖤",
    "Aparece como o título da live embaixo do nome dela.":
        "Shows as the live title under her name.",
    "Sobre mim": "About me",
    "Frase do status": "Status phrase",
    "Online": "Online",
    "Ausente": "Idle",
    "Não perturbe": "Do not disturb",
    "Invisível": "Invisible",
    "Transmitindo": "Streaming",
    "Buscar emoji": "Search emoji",
    "Tirar emoji": "Remove emoji",
    "Emoji do status": "Status emoji",
    "Escolher emoji": "Choose emoji",
    "Sem emoji": "No emoji",
    "Tirar": "Remove",
    "Encontre o emoji perfeito": "Find the perfect emoji",
    "Frequentes": "Frequently used",
    "Dos servidores dela": "From her servers",
    "Da internet (emoji.gg)": "From the internet (emoji.gg)",
    "público": "public",
    "servidor dela": "her server",
    "emoji comum": "standard emoji",
    "Toca pra escolher o emoji que fica do lado do texto do status. Busca pelo nome: aparece emoji comum, dos servidores dela e público da internet. Na transmissão a bolinha roxa manda e o emoji não aparece.":
        "Tap to choose the emoji that sits beside the status text. Search by name: standard emojis, hers from her servers and public ones from the internet show up. While streaming the purple dot wins and the emoji doesn't show.",
    "Digita o nome do emoji: aparece enquanto digita. Em inglês acha mais, tipo cat, pepe ou heart.":
        "Type the emoji name: results show as you type. English finds more, like cat, pepe or heart.",
    "Texto de atividade / status": "Activity / status text",
    "Texto de atividade": "Activity text",
    "Frasezinha embaixo do nome dela, até 128 caracteres.":
        "Little phrase under her name, up to 128 characters.",
    "O emoji que fica do lado dela você escolhe no seletor Emoji do status aqui em cima, não dentro do texto. Atenção: no status o Discord":
        "The emoji beside it is chosen in the Status emoji picker above, not inside the text. Careful: in the status, Discord does",
    "não": "not",
    "formata markdown (nada de **negrito** de verdade) — por isso B, I e código aqui viram fonte Unicode, e as fontes estilizadas funcionam. Spoiler, citação e título só na bio.":
        "format markdown (no real **bold**) — that's why B, I and code here become Unicode fonts, and stylized fonts work. Spoiler, quote and heading are bio only.",
    "Funções": "Features",
    "Liga e desliga o que ela faz. Chavinha acesa em dourado = ligado.":
        "Turn what she does on and off. Switch lit in gold = on.",
    "Idiomas": "Languages",
    "Língua da Clair": "Clair's language",
    "Português (língua materna)": "Português (native language)",
    "A língua que ela usa pra conversar com você no Discord. Português é a língua materna dela.":
        "The language she uses to talk with you on Discord. Portuguese is her native language.",
    "Língua do site": "Site language",
    "Muda os textos deste site. Português é o padrão. Aperta Salvar pra guardar a escolha.":
        "Changes the texts on this site. Portuguese is the default. Tap Save to keep your choice.",
    "Inteligência artificial": "Artificial intelligence",
    "Ela conversa e responde como gente": "She chats and replies like a person",
    "Moderação": "Moderation",
    "Apaga xingamento e castiga quem passar do limite":
        "Deletes swearing and punishes whoever crosses the line",
    "Voz na call": "Voice in call",
    "Ela fala por voz dentro da call": "She speaks by voice inside the call",
    "Responder outras pessoas": "Reply to other people",
    "Ela conversa com quem falar com ela. Você, o dono, ela sempre responde, sem chavinha. Desligado, só você e os autorizados. Administração e suas coisas continuam só suas.":
        "She talks to whoever talks to her. You, the owner, she always replies to, no switch. Off, only you and the authorized people. Administration and your things stay yours only.",
    "Responder só ao Gabriel": "Reply only to Gabriel",
    "Ignora todo mundo, menos você e os autorizados":
        "Ignores everyone except you and the authorized people",
    "Avisos de terceiros": "Third-party alerts",
    "Te avisa no privado quando alguém tenta falar com ela":
        "Alerts you privately when someone tries to talk to her",
    "Aviso de servidor novo": "New server alert",
    "Te avisa quando colocarem ela em um servidor":
        "Alerts you when someone adds her to a server",
    "Quem pode falar com ela": "Who can talk to her",
    "Além de você, quem ela escuta — e a palavra secreta pra ela te reconhecer.":
        "Besides you, who she listens to — and the secret word for her to recognize you.",
    "Pessoas autorizadas": "Authorized people",
    "Uma pessoa por linha: ID do Discord e, se quiser, o nome":
        "One person per line: Discord ID and, if you want, the name",
    "Você, Gabriel, sempre pode. Aqui vão só as outras pessoas. O ID você pega tocando no perfil da pessoa com o Modo Desenvolvedor ligado.":
        "You, Gabriel, always can. Only other people go here. You get the ID by tapping the person's profile with Developer Mode on.",
    "Palavra secreta do dono": "Owner's secret word",
    "Só funciona no privado dela.": "Only works in her DMs.",
    "Palavra secreta do dono (só no privado dela)":
        "Owner's secret word (only in her DMs)",
    "Já tem palavra definida — digita só pra trocar":
        "A word is already set — type only to change it",
    "Nenhuma palavra definida": "No word set",
    "✅ Já existe uma palavra definida. Deixa vazio pra manter a mesma. Quem mandar essa palavra no privado dela é reconhecido como você por 1 hora, e ela te avisa na conta principal. A palavra não fica guardada aqui, só uma impressão dela.":
        "✅ A word is already set. Leave empty to keep the same one. Whoever sends that word in her DMs is recognized as you for 1 hour, and she alerts your main account. The word itself isn't stored here, only a fingerprint of it.",
    "Nenhuma palavra definida ainda. Quem mandar essa palavra no privado dela é reconhecido como você por 1 hora, e ela te avisa na conta principal. A palavra não fica guardada aqui, só uma impressão dela.":
        "No word set yet. Whoever sends that word in her DMs is recognized as you for 1 hour, and she alerts your main account. The word itself isn't stored here, only a fingerprint of it.",
    "Apagar a palavra secreta": "Delete the secret word",
    "Desliga esse reconhecimento": "Turns off this recognition",
    "O que ela faz quando alguém escreve palavra proibida no servidor.":
        "What she does when someone writes a forbidden word in the server.",
    "Palavras proibidas": "Forbidden words",
    "Palavras bloqueadas (uma por linha)": "Blocked words (one per line)",
    "Se alguém escrever uma dessas, ela age na hora. Você nunca é castigado.":
        "If someone writes one of these, she acts right away. You are never punished.",
    "Apagar a mensagem": "Delete the message",
    "Some na hora do canal": "Disappears from the channel right away",
    "Te avisar no privado": "Alert you privately",
    "Quem foi, onde e quantas vezes": "Who it was, where and how many times",
    "Castigos": "Punishments",
    "Silêncio que aumenta a cada vez, até o banimento.":
        "A timeout that grows each time, up to the ban.",
    "Castigo de silêncio, em minutos (1ª, 2ª, 3ª, 4ª vez)":
        "Timeout punishment, in minutes (1st, 2nd, 3rd, 4th time)",
    "Exemplo: 2, 3, 4, 5 — cada vez que a pessoa repete, o silêncio aumenta.":
        "Example: 2, 3, 4, 5 — each time the person repeats it, the timeout grows.",
    "Banir na vez número": "Ban on time number",
    "Na vez que você escolher, ela bane a pessoa de vez.":
        "On the time you choose, she bans the person for good.",
    "Bem-vindos": "Welcome",
    "A mensagem que ela manda quando alguém novo entra no servidor.":
        "The message she sends when someone new joins the server.",
    "Ligar e onde mandar": "Turn on and where to send",
    "Boas-vindas ligadas": "Welcome messages on",
    "Quando alguém novo entrar no servidor": "When someone new joins the server",
    "⚠️ Está desligado — liga a chave acima pra valer.":
        "⚠️ It's off — turn on the switch above for it to work.",
    "Canal de boas-vindas (ID ou nome do canal)":
        "Welcome channel (ID or channel name)",
    "ex.: bem-vindos": "e.g. welcome",
    "Estilo das boas-vindas": "Welcome style",
    "Só o cartão (imagem), sem embed": "Card only (image), no embed",
    "Só o embed (caixinha colorida)": "Embed only (colored box)",
    "Cartão + embed (os dois)": "Card + embed (both)",
    "Escolhe o que ela manda. A prévia mostra só o que vai ser enviado.":
        "Choose what she sends. The preview shows only what will be sent.",
    "👀 Prévia do embed": "👀 Embed preview",
    "👀 Prévia do cartão": "👀 Card preview",
    "exemplo": "example",
    "✉️ Embed (caixinha colorida)": "✉️ Embed (colored box)",
    "Título do embed": "Embed title",
    "Mensagem do embed": "Embed message",
    "Cor do embed": "Embed color",
    "Texto do rodapé": "Footer text",
    "Mostrar foto do membro": "Show member's photo",
    "Foto de perfil dele dentro do embed": "Their profile photo inside the embed",
    "🖼️ Cartão de imagem": "🖼️ Image card",
    "Mensagem de texto que vai junto da imagem":
        "Text message that goes with the image",
    "Deixa vazio se quiser só o cartãozinho, sem texto nenhum junto.":
        "Leave empty if you want just the little card, with no text at all.",
    "Imagem de fundo do cartão": "Card background image",
    "Até 2 MB. Vazio mantém o atual.": "Up to 2 MB. Empty keeps the current one.",
    "Texto de cima do cartão": "Card top text",
    "Texto de baixo do cartão": "Card bottom text",
    "Cor do texto do cartão": "Card text color",
    "Tamanho do cartão": "Card size",
    "Largo — 1000×500 (o de sempre)": "Wide — 1000×500 (the usual one)",
    "Grande — 1200×600": "Large — 1200×600",
    "Quadrado — 900×900": "Square — 900×900",
    "Alto — 800×1000": "Tall — 800×1000",
    "Posição da foto de quem entra": "New member photo position",
    "⬅️ Esquerda": "⬅️ Left",
    "⏺️ Centro (foto em cima, textos embaixo)":
        "⏺️ Center (photo on top, texts below)",
    "➡️ Direita": "➡️ Right",
    "Formato da foto": "Photo shape",
    "⭕ Círculo (redonda)": "⭕ Circle (round)",
    "🔲 Quadrado arredondado": "🔲 Rounded square",
    "⬛ Quadrado": "⬛ Square",
    "Tamanho da foto": "Photo size",
    "Borda na foto": "Photo border",
    "Contorno colorido em volta da foto de quem entra":
        "Colored outline around the new member's photo",
    "Cor da borda": "Border color",
    "Grossura da borda": "Border thickness",
    "💌 Privado": "💌 DM",
    "Mensagem no privado": "DM message",
    "Ela manda boas-vindas no privado do membro novo":
        "She sends a welcome DM to the new member",
    "Texto da mensagem no privado": "DM message text",
    "Prévia do privado": "DM preview",
    "🧪 Teste": "🧪 Test",
    "Canal do teste (ID ou nome do canal)": "Test channel (ID or channel name)",
    "Ela manda de verdade nesse canal, com você de exemplo.":
        "She really sends it in that channel, with you as the example.",
    "🧪 Enviar teste no servidor": "🧪 Send test to the server",
    "Salva como está na tela e manda em poucos segundos.":
        "Saves as it is on screen and sends in a few seconds.",
    "Depois de salvar, ela pega as mudanças sozinha em poucos segundos.":
        "After saving, she picks up the changes on her own in a few seconds.",
    "Sair": "Log out",
    "💾 Salvar": "💾 Save",
    "＋ Quem entrou": "＋ Who joined",
    "＋ Quem convidou": "＋ Who invited",
    "＋ Convites": "＋ Invites",
    "＋ Hora": "＋ Time",
    "＋ Servidor": "＋ Server",
    "＋ Membros": "＋ Members",
    "Toque para colocar na mensagem": "Tap to put it in the message",
    "Salvo! Ela pega em poucos segundos 🖤":
        "Saved! She'll pick it up in a few seconds 🖤",
    "Teste pedido! Ela manda em poucos segundos 🖤":
        "Test requested! She'll send it in a few seconds 🖤",
    # Aba AutoMod
    "🤖 AutoMod": "🤖 AutoMod",
    "AutoMod": "AutoMod",
    "Fiscalização automática das mensagens do servidor. Cada regra tem sua chavinha: tudo nasce desligado, você liga o que quiser. Você nunca é castigado.":
        "Automatic watch over server messages. Each rule has its own switch: everything starts off, you turn on what you want. You are never punished.",
    "O que fazer quando pegar": "What to do when it catches something",
    "Apagar a mensagem": "Delete the message",
    "Avisar a pessoa": "Warn the person",
    "Apagar e avisar": "Delete and warn",
    "Palavras proibidas do AutoMod": "AutoMod forbidden words",
    "Se alguém escrever uma dessas palavras no servidor, ela age na hora.":
        "If someone writes one of these words in the server, she acts right away.",
    "Texto repetido": "Repeated text",
    "A mesma mensagem repetida várias vezes seguidas.":
        "The same message repeated several times in a row.",
    "Repetições pra pegar": "Repetitions to catch",
    "Em quantos segundos": "Within how many seconds",
    "Convites de servidor": "Server invites",
    "Apaga convite de outro servidor do Discord (discord.gg/…).":
        "Deletes invites to other Discord servers (discord.gg/…).",
    "Links externos": "External links",
    "Pega link de site na mensagem, menos os permitidos abaixo.":
        "Catches website links in messages, except the allowed ones below.",
    "Links permitidos (um por linha)": "Allowed links (one per line)",
    "ex.: youtube.com": "e.g. youtube.com",
    "Site que pode passar, mesmo com a regra ligada. Pode ser só o nome do site, tipo youtube.com.":
        "Sites that may pass even with the rule on. Just the site name is fine, like youtube.com.",
    "Excesso de maiúsculas": "Excessive caps",
    "Mensagem gritando, quase tudo em letra maiúscula.":
        "Shouting messages, almost all in capital letters.",
    "Porcentagem de maiúsculas pra pegar": "Caps percentage to catch",
    "70 quer dizer: se 70% das letras forem maiúsculas, ela pega. Mensagem curtinha não conta.":
        "70 means: if 70% of the letters are capitals, she catches it. Very short messages don't count.",
    "Excesso de emojis, spoilers e menções": "Excessive emojis, spoilers and mentions",
    "Mensagem lotada de emoji, spoiler ou marcando gente demais.":
        "Messages stuffed with emojis, spoilers or mentioning too many people.",
    "Máximo de emojis": "Max emojis",
    "Máximo de spoilers": "Max spoilers",
    "Máximo de menções": "Max mentions",
    "Texto zalgo": "Zalgo text",
    "Aquele texto todo deformado, cheio de risquinho em cima e embaixo das letras.":
        "That deformed text full of little marks above and below the letters.",
    "Anti-spam": "Anti-spam",
    "Muita mensagem em pouco tempo, da mesma pessoa.":
        "Too many messages in a short time, from the same person.",
    "Mensagens pra pegar": "Messages to catch",
    "Escalada dos avisos": "Warning escalation",
    "Cada aviso conta. Depois de tantos avisos, ela silencia ou bane. Zero desliga.":
        "Each warning counts. After so many warnings, she silences or bans. Zero turns it off.",
    "Silenciar depois de quantos avisos (0 = desligado)":
        "Silence after how many warnings (0 = off)",
    "Silêncio de quantos minutos": "Silence for how many minutes",
    "Banir depois de quantos avisos (0 = desligado)":
        "Ban after how many warnings (0 = off)",
    "Exceções": "Exemptions",
    "Onde e quem o AutoMod não fiscaliza. Você sempre fica de fora do castigo.":
        "Where and who AutoMod doesn't watch. You are always exempt from punishment.",
    "Canais isentos (um por linha: nome ou ID)":
        "Exempt channels (one per line: name or ID)",
    "ex.: comandos-bot": "e.g. bot-commands",
    "Cargos isentos (um por linha: nome ou ID)":
        "Exempt roles (one per line: name or ID)",
    "ex.: Moderador": "e.g. Moderator",
    "Quem tiver um desses cargos pode escrever sem o AutoMod pegar.":
        "Anyone with one of these roles can write without AutoMod catching it.",
}

_lock = threading.Lock()


def load_config():
    with _lock:
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return json.loads(json.dumps(DEFAULT_CONFIG))
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    for section, values in data.items():
        if isinstance(values, dict) and isinstance(cfg.get(section), dict):
            cfg[section].update(values)
        else:
            cfg[section] = values
    cfg["idioma"] = normalizar_idioma(cfg.get("idioma"))
    cfg["idioma_site"] = normalizar_idioma(cfg.get("idioma_site"))
    return cfg


def save_config(cfg, preservar_data=False):
    import datetime

    if not preservar_data or not cfg.get("atualizado_em"):
        cfg["atualizado_em"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with _lock:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)


# ---------- catálogo de emojis/figurinhas (publicado pela Clair) ----------
def load_emojis_state():
    try:
        with open(EMOJIS_STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {"emojis": [], "figurinhas": [], "atualizado_em": "",
            "confirmacao": {}}


def save_emojis_state(state):
    with _lock:
        tmp = EMOJIS_STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, EMOJIS_STATE_PATH)


# ---------- perfil atual no Discord (publicado pela Clair) ----------
# Separado da config editável: é só leitura do estado real dela no
# Discord (foto/banner/username/apelido/status), pra prévia mostrar
# exatamente como está lá ao carregar a página. Nunca entra na
# config nem no backup, então não sobrescreve o que Gabriel salvou
# nem faz a Clair reaplicar imagem antiga. Se o Render resetar, ela
# republica sozinha em até 1 minuto.
_RE_FOTO_DISCORD = re.compile(
    r"https://cdn\.discordapp\.com/(?:avatars/\d+/[A-Za-z0-9_]+"
    r"\.(?:png|jpg|jpeg|gif|webp)|embed/avatars/\d+\.png)"
    r"(?:\?size=\d+)?")
_RE_BANNER_DISCORD = re.compile(
    r"https://cdn\.discordapp\.com/banners/\d+/[A-Za-z0-9_]+"
    r"\.(?:png|jpg|jpeg|gif|webp)(?:\?size=\d+)?")


def _limpar_perfil_atual(dados):
    if not isinstance(dados, dict):
        return None
    foto = str(dados.get("foto_url") or "")
    banner = str(dados.get("banner_url") or "")
    return {
        "foto_url": foto if _RE_FOTO_DISCORD.fullmatch(foto) else "",
        "banner_url": banner if _RE_BANNER_DISCORD.fullmatch(banner) else "",
        "username": str(dados.get("username") or "")[:64],
        "apelido": str(dados.get("apelido") or "")[:64],
        "status": str(dados.get("status") or "")[:32],
        "atualizado_em": str(dados.get("atualizado_em") or "")[:64],
    }


def load_perfil_atual():
    try:
        with open(PERFIL_ATUAL_PATH, "r", encoding="utf-8") as f:
            limpo = _limpar_perfil_atual(json.load(f))
        if limpo is not None:
            return limpo
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {"foto_url": "", "banner_url": "", "username": "",
            "apelido": "", "status": "", "atualizado_em": ""}


def save_perfil_atual(perfil):
    with _lock:
        tmp = PERFIL_ATUAL_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(perfil, f, ensure_ascii=False)
        os.replace(tmp, PERFIL_ATUAL_PATH)


# ---------- servidores onde ela está (publicado pela Clair) ----------
# Mesmo esquema do perfil atual: só leitura, separado da config.
# Ela republica a cada minuto e ao entrar/sair de servidor.
_RE_ICONE_DISCORD = re.compile(
    r"https://cdn\.discordapp\.com/icons/\d+/[A-Za-z0-9_]+"
    r"\.(?:png|jpg|jpeg|gif|webp)(?:\?size=\d+)?")


def _limpar_servidores(dados):
    if not isinstance(dados, dict):
        return None
    servidores = []
    for item in (dados.get("servidores") or [])[:200]:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "")
        if not sid.isdigit():
            continue
        icone = str(item.get("icone_url") or "")
        try:
            membros = max(0, int(item.get("membros") or 0))
        except (TypeError, ValueError):
            membros = 0
        dono_id = str(item.get("dono_id") or "")
        servidores.append({
            "id": sid,
            "nome": str(item.get("nome") or "")[:100],
            "membros": membros,
            "icone_url": icone if _RE_ICONE_DISCORD.fullmatch(icone) else "",
            "dono": str(item.get("dono") or "")[:64],
            "dono_id": dono_id if dono_id.isdigit() else "",
        })
    return {"servidores": servidores,
            "atualizado_em": str(dados.get("atualizado_em") or "")[:64]}


def load_servidores():
    try:
        with open(SERVIDORES_PATH, "r", encoding="utf-8") as f:
            limpo = _limpar_servidores(json.load(f))
        if limpo is not None:
            return limpo
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {"servidores": [], "atualizado_em": ""}


def save_servidores(dados):
    with _lock:
        tmp = SERVIDORES_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        os.replace(tmp, SERVIDORES_PATH)


# ---------- emojis públicos (emoji.gg) ----------
# A API pública do emoji.gg devolve o catálogo inteiro (imagem no CDN
# deles, sem código do Discord). Buscamos no máximo a cada 6 horas e
# filtramos aqui; a Clair importa o escolhido como emoji dela mesma.
_EMOJIS_PUBLICOS_CACHE = {"quando": 0.0, "itens": []}
_EMOJIS_PUBLICOS_LOCK = threading.Lock()
EMOJIS_PUBLICOS_TTL = 6 * 60 * 60


def buscar_emojis_publicos(termo):
    import time as _time

    termo = " ".join(str(termo or "").split())[:60]
    with _EMOJIS_PUBLICOS_LOCK:
        idade = _time.time() - _EMOJIS_PUBLICOS_CACHE["quando"]
        if idade > EMOJIS_PUBLICOS_TTL or not _EMOJIS_PUBLICOS_CACHE["itens"]:
            try:
                req = Request("https://emoji.gg/api/", headers={
                    "User-Agent": "ClairSite/1.0 (painel do dono)"})
                with urlopen(req, timeout=25) as resp:
                    dados = json.loads(resp.read().decode("utf-8", "replace"))
                itens = []
                for item in dados if isinstance(dados, list) else []:
                    url = str(item.get("image") or "")
                    nome = str(item.get("title") or "")[:64]
                    if not nome or not re.fullmatch(
                            r"https://cdn3\.emoji\.gg/emojis/[A-Za-z0-9_.-]+", url):
                        continue
                    itens.append({
                        "id": str(item.get("id") or ""),
                        "nome": nome,
                        "animado": url.lower().endswith(".gif"),
                        "url": url,
                        "servidor": "emoji.gg (público)",
                        "faves": int(item.get("faves") or 0),
                    })
                if itens:
                    _EMOJIS_PUBLICOS_CACHE["itens"] = itens
                    _EMOJIS_PUBLICOS_CACHE["quando"] = _time.time()
            except Exception:
                if not _EMOJIS_PUBLICOS_CACHE["itens"]:
                    raise
        catalogo = list(_EMOJIS_PUBLICOS_CACHE["itens"])
    def _norm(t):
        t = unicodedata.normalize("NFD", str(t).lower())
        return "".join(c for c in t if unicodedata.category(c) != "Mn")

    palavras = [w for w in re.split(r"[^a-z0-9]+", _norm(termo)) if w]
    achados = [x for x in catalogo
               if palavras and all(w in _norm(x["nome"]) for w in palavras)]
    achados.sort(key=lambda x: (-x["faves"], x["nome"].lower()))
    return achados[:60], len(catalogo)


# ---------- editor da bio/status: :nome: vira emoji ----------
# Ele digita :pepe: e a prévia mostra o emoji. Ao salvar, emoji dos
# servidores dela já vira código aqui; emoji público fica como :nome:
# na config e a Clair importa/resolve ao aplicar (e grava o código).
_RE_PLACEHOLDER_EMOJI = re.compile(r"(?<!<):([A-Za-z0-9_]{2,32}):(?!\d+>)")
_RE_CODIGO_EMOJI = re.compile(r"<a?:[A-Za-z0-9_]{2,32}:\d{5,25}>")


def _norm_nome_emoji(nome):
    t = unicodedata.normalize("NFD", str(nome or "").strip().lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def _mapa_catalogo_emojis():
    mapa = {}
    for item in load_emojis_state().get("emojis") or []:
        codigo = str(item.get("codigo") or "")
        nome = _norm_nome_emoji(item.get("nome"))
        if nome and _RE_CODIGO_EMOJI.fullmatch(codigo):
            mapa.setdefault(nome, codigo)
    return mapa


def _resolver_placeholders_catalogo(texto, mapa=None):
    mapa = _mapa_catalogo_emojis() if mapa is None else mapa
    return _RE_PLACEHOLDER_EMOJI.sub(
        lambda m: mapa.get(_norm_nome_emoji(m.group(1)), m.group(0)),
        str(texto or ""))


def _estimar_tamanho_bio(texto):
    """Tamanho final estimado: :nome: público vira código longo."""
    total = len(texto)
    for m in _RE_PLACEHOLDER_EMOJI.finditer(texto):
        total += max(0, 34 - len(m.group(0)))
    return total


def _limpar_item_catalogo(item):
    if not isinstance(item, dict):
        return None
    url = str(item.get("url") or "")
    if not (url.startswith("https://cdn.discordapp.com/")
            or url.startswith("https://media.discordapp.net/")):
        return None
    item_id = str(item.get("id") or "")
    if not item_id.isdigit():
        return None
    return {
        "id": item_id,
        "nome": str(item.get("nome") or "")[:64],
        "animado": bool(item.get("animado")),
        "url": url[:300],
        "servidor": str(item.get("servidor") or "")[:100],
        "servidor_id": str(item.get("servidor_id") or "")[:32],
        "codigo": str(item.get("codigo") or "")[:120],
        "formato": str(item.get("formato") or "")[:32],
    }


# ---------- sessão ----------
def make_session_cookie():
    token = secrets.token_urlsafe(24)
    sig = hmac.new(SECRET_KEY.encode(), token.encode(), hashlib.sha256).hexdigest()
    return f"{token}.{sig}"


def valid_session(value):
    if not value or "." not in value:
        return False
    token, sig = value.rsplit(".", 1)
    expected = hmac.new(SECRET_KEY.encode(), token.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


# ---------- HTML ----------
CSS = """
/* ===== v26: reformulação completa — atelier claro =====
   Gabriel rejeitou o vermelho antigo e o preto/dourado: "muda tudo,
   quero ser surpreendido". Direção nova: fundo marfim claro, tinta
   ameixa, violeta vivo e lavanda; topo, abas, cartões, login,
   botões e chavinhas redesenhados. As prévias estilo Discord
   mantêm as cores do Discord por dentro. */
:root{
  --marfim:#f6f1e7; --papel:#fffdf8; --tinta:#241430; --tinta-2:#4a3560;
  --violeta:#6d28d9; --violeta-2:#8b5cf6; --rosa:#d946ef;
  --lavanda:#e9e2f7; --lavanda-2:#d9cbf2; --muted:#7a6a8c;
  --linha:#e3d8ef; --sombra:0 18px 44px rgba(58,32,96,.14);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;color:var(--tinta);
  font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;
  background:
    radial-gradient(560px 380px at 108% -6%,rgba(217,70,239,.20),transparent 62%),
    radial-gradient(640px 460px at -18% 8%,rgba(139,92,246,.22),transparent 64%),
    linear-gradient(180deg,#faf5ea 0%,var(--marfim) 42%,#f1e9f6 100%);
  background-attachment:fixed;min-height:100vh}
::selection{background:rgba(139,92,246,.35)}
.wrap{max-width:820px;margin:0 auto;padding:26px 18px 128px}

/* ---- topo novo: monograma + nome à esquerda, régua violeta ---- */
.masthead{display:flex;align-items:center;gap:16px;padding:10px 2px 20px;
  border-bottom:3px solid var(--tinta);margin-bottom:18px}
.monograma{flex:none;width:58px;height:58px;border-radius:50%;
  background:conic-gradient(from 210deg,var(--violeta),var(--rosa),#f59e0b,var(--violeta));
  display:flex;align-items:center;justify-content:center;
  box-shadow:0 10px 26px rgba(109,40,217,.38),inset 0 0 0 3px rgba(255,255,255,.55)}
.monograma span{font-family:Georgia,'Times New Roman',serif;font-style:italic;
  font-size:1.9rem;color:#fff;line-height:1;transform:translateY(-1px)}
.masthead-txt{min-width:0}
h1{font-family:Georgia,'Times New Roman',serif;font-style:italic;font-weight:400;
  font-size:2.6rem;line-height:1;margin:0;letter-spacing:.01em;color:var(--tinta)}
h1 .ponto{color:var(--violeta)}
.sub{color:var(--tinta-2);font-size:.82rem;letter-spacing:.22em;
  text-transform:uppercase;margin-top:6px}
.topo{text-align:left}
.eyes{display:none}

/* ---- navegação nova: grade de blocos tocáveis ---- */
.tabs{position:sticky;top:10px;z-index:20;display:grid;
  grid-template-columns:repeat(3,1fr);gap:8px;padding:8px;
  background:rgba(255,253,248,.88);backdrop-filter:blur(10px);
  border:1px solid var(--linha);border-radius:22px;box-shadow:var(--sombra);
  margin-bottom:20px}
.tabs button{appearance:none;border:1px solid transparent;background:transparent;
  color:var(--tinta-2);border-radius:15px;padding:12px 6px;min-height:52px;
  font-family:inherit;font-size:.92rem;font-weight:700;cursor:pointer;
  display:flex;align-items:center;justify-content:center;gap:6px;
  transition:background .15s,color .15s,transform .1s}
.tabs button:active{transform:scale(.97)}
.tabs button.ativa{background:linear-gradient(135deg,var(--violeta),var(--rosa));
  color:#fff;box-shadow:0 8px 20px rgba(109,40,217,.38)}

/* ---- seções como folhas de papel ---- */
section.card{display:none}
section.card.visivel{display:block;animation:surge .25s ease}
@keyframes surge{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.card{background:var(--papel);border:1px solid var(--linha);border-radius:26px;
  padding:26px 22px;margin:0 0 20px;box-shadow:var(--sombra)}
.card h2{font-family:Georgia,'Times New Roman',serif;font-style:italic;
  font-weight:400;font-size:1.9rem;line-height:1.1;color:var(--tinta);
  margin:0 0 6px;display:flex;align-items:center;gap:12px}
.card h2 .h2-ico{font-style:normal;font-size:1.3rem;width:46px;height:46px;flex:none;
  display:inline-flex;align-items:center;justify-content:center;border-radius:50%;
  background:var(--lavanda);box-shadow:inset 0 0 0 1px var(--lavanda-2)}
.aba-desc{color:var(--muted);font-size:.95rem;line-height:1.55;margin:0 0 10px 58px}
.grupo{margin-top:30px;padding-top:22px;border-top:1px dashed var(--lavanda-2)}
.grupo:first-of-type{border-top:none;margin-top:14px;padding-top:0}
.grupo-titulo{display:flex;align-items:center;gap:11px;margin:0;
  font-size:.84rem;font-weight:800;letter-spacing:.18em;text-transform:uppercase;
  color:var(--violeta)}
.grupo-titulo .g-ico{width:36px;height:36px;flex:none;display:inline-flex;
  align-items:center;justify-content:center;border-radius:12px;font-size:1rem;
  background:linear-gradient(145deg,var(--lavanda),#f6e8fb);
  box-shadow:inset 0 0 0 1px var(--lavanda-2)}
.grupo-desc{color:var(--muted);font-size:.88rem;line-height:1.5;margin:6px 0 2px 47px}

/* ---- campos ---- */
label{display:block;margin:18px 0 7px;color:var(--tinta);font-weight:700;font-size:.95rem}
.hint{color:var(--muted);font-size:.85rem;line-height:1.55;margin-top:7px}
input[type=text],input[type=password],textarea,select{width:100%;
  background:#fff;border:1.5px solid var(--lavanda-2);color:var(--tinta);
  border-radius:16px;padding:14px 15px;font-size:1rem;font-family:inherit;
  transition:border-color .15s,box-shadow .15s}
textarea{min-height:88px;resize:vertical;line-height:1.5}
input[type=text]:focus,input[type=password]:focus,textarea:focus,select:focus{
  border-color:var(--violeta);box-shadow:0 0 0 4px rgba(139,92,246,.22);outline:none}
input[type=color]{width:100%;height:52px;background:#fff;cursor:pointer;
  border:1.5px solid var(--lavanda-2);border-radius:16px;padding:5px}
input[type=file]{width:100%;background:#fbf7ff;border:1.5px dashed var(--violeta-2);
  border-radius:16px;padding:14px;color:var(--tinta-2);font-size:.95rem}
input[type=file]::file-selector-button{background:var(--violeta);color:#fff;border:none;
  border-radius:999px;padding:10px 16px;margin-right:12px;font-family:inherit;
  font-weight:700;cursor:pointer}
input[type=range]{width:100%;accent-color:var(--violeta);height:38px}
a{color:var(--violeta);font-weight:700}

/* ---- linhas liga/desliga ---- */
.row{display:flex;align-items:center;justify-content:space-between;gap:16px;
  padding:16px 2px;border-bottom:1px solid var(--linha)}
.row:last-child{border-bottom:none}
.row span{font-size:1rem;font-weight:700;color:var(--tinta)}
.row small{display:block;color:var(--muted);font-size:.84rem;font-weight:400;
  line-height:1.45;margin-top:3px}
label.switch{margin:0;display:inline-block}
.switch{position:relative;width:60px;height:34px;flex:none}
.switch input{opacity:0;width:0;height:0;position:absolute}
.slider{position:absolute;inset:0;background:#ddd2ee;border-radius:999px;
  transition:.2s;cursor:pointer;box-shadow:inset 0 2px 6px rgba(58,32,96,.18)}
.slider:before{content:"";position:absolute;width:26px;height:26px;left:4px;top:4px;
  background:#fff;border-radius:50%;transition:.2s;
  box-shadow:0 3px 8px rgba(58,32,96,.30)}
.switch input:checked + .slider{background:linear-gradient(90deg,var(--violeta),var(--rosa))}
.switch input:checked + .slider:before{transform:translateX(26px)}
.switch input:focus-visible + .slider{box-shadow:0 0 0 4px rgba(139,92,246,.35)}

/* ---- botões ---- */
.btn{display:block;width:100%;border:none;cursor:pointer;font-family:inherit;
  background:linear-gradient(135deg,var(--violeta) 0%,#9333ea 55%,var(--rosa) 130%);
  color:#fff;border-radius:999px;padding:17px 20px;font-size:1.02rem;font-weight:800;
  letter-spacing:.14em;text-transform:uppercase;
  box-shadow:0 14px 30px rgba(109,40,217,.36);transition:transform .1s}
.btn:active{transform:scale(.985)}
.btn.teste{background:#fff;border:1.5px solid var(--violeta-2);color:var(--violeta);
  box-shadow:none;margin-top:14px}
.savebar{position:fixed;left:0;right:0;bottom:0;z-index:30;
  padding:14px 18px calc(14px + env(safe-area-inset-bottom));
  background:linear-gradient(180deg,rgba(246,241,231,0),rgba(246,241,231,.96) 34%)}
.savebar .btn{max-width:784px;margin:0 auto}
.toast{position:fixed;left:50%;bottom:calc(98px + env(safe-area-inset-bottom));
  transform:translateX(-50%);z-index:40;max-width:min(92vw,520px);
  background:var(--tinta);color:#f3ecff;border-radius:999px;padding:13px 22px;
  box-shadow:0 16px 38px rgba(36,20,48,.4);font-size:.95rem;font-weight:700;
  text-align:center;line-height:1.4}
.msg{border-radius:16px;padding:13px 16px;margin:14px 0;text-align:center;line-height:1.5}
.msg.ok,.ok{background:#e7f7e9;border:1px solid #9fd3a8;color:#1d5c2a}
.msg.err,.err{background:#fdecec;border:1px solid #f3b3b3;color:#8c1d1d}
.off-note{color:#b3261e;font-size:.88rem;margin-top:8px;display:none}
.testbox{margin-top:24px;border:1.5px dashed var(--violeta-2);border-radius:20px;
  padding:18px;background:#fbf7ff}
.ajuste-valor{color:var(--violeta);font-weight:800;font-size:.88rem}
img.preview{max-width:120px;border-radius:50%;border:3px solid var(--violeta-2);
  display:block;margin-top:10px}
img.preview.banner{max-width:100%;border-radius:16px}

/* ---- login novo ---- */
.login{max-width:420px;margin:9vh auto 0;text-align:left}
.login .masthead{border-bottom:none;margin-bottom:8px;padding-bottom:6px}
.login .monograma{width:72px;height:72px}
.login .monograma span{font-size:2.4rem}
.login h1{font-size:3.4rem}
.login .card{padding:28px 24px;border-radius:28px}
.login label{margin-top:0}

/* ---- blocos dobráveis ---- */
details.bloco{border:1.5px solid var(--linha);border-radius:18px;margin:14px 0;
  background:#fffefb}
details.bloco>summary{cursor:pointer;padding:17px 18px;font-size:1rem;font-weight:800;
  color:var(--tinta);list-style:none;min-height:54px}
details.bloco>summary::-webkit-details-marker{display:none}
details.bloco>summary:after{content:"＋";float:right;color:var(--violeta);font-weight:800}
details.bloco[open]>summary:after{content:"－"}
details.bloco .bloco-corpo{padding:0 18px 18px}

/* ---- prévia (moldura nova, Discord fiel por dentro) ---- */
.prev-label{margin:22px 0 10px;color:var(--violeta);font-weight:800;
  letter-spacing:.18em;text-transform:uppercase;font-size:.76rem}
.discord{background:#313338;border-radius:18px;padding:16px;
  font-family:'Segoe UI',Helvetica,Arial,sans-serif;color:#dbdee1;text-align:left;
  box-shadow:0 14px 34px rgba(36,20,48,.28)}
.discord .chan{color:#949ba4;font-size:.85rem;margin-bottom:12px}
.dmsg{display:flex;gap:12px}
.davatar{width:40px;height:40px;border-radius:50%;background:#5865f2;flex:none;
  object-fit:cover;display:flex;align-items:center;justify-content:center;
  font-size:1.1rem;color:#fff;overflow:hidden}
.davatar img{width:100%;height:100%;object-fit:cover}
.dname{color:#f2f3f5;font-weight:600;font-size:.98rem}
.appbadge{background:#5865f2;color:#fff;font-size:.62rem;font-weight:700;
  border-radius:4px;padding:2px 5px;vertical-align:2px;margin-left:4px}
.dtime{color:#949ba4;font-size:.75rem;margin-left:6px}
.embed{background:#2b2d31;border-left:4px solid var(--violeta-2);border-radius:6px;
  padding:12px 14px;margin-top:6px;max-width:520px;display:flex;gap:12px}
.embed .etxt{flex:1;min-width:0}
.embed .etitle{color:#f2f3f5;font-weight:700;margin-bottom:6px;word-wrap:break-word}
.embed .edesc{font-size:.92rem;line-height:1.4;white-space:pre-wrap;word-wrap:break-word}
.embed .efoot{color:#b5bac1;font-size:.75rem;margin-top:10px}
.embed .ethumb{width:72px;height:72px;border-radius:8px;background:#5865f2;flex:none;
  display:flex;align-items:center;justify-content:center;font-size:1.8rem;overflow:hidden}
.mention{background:rgba(88,101,242,.3);color:#c9cdfb;border-radius:4px;padding:0 3px;font-weight:600}
.dmp{background:#1e1f22;border-radius:18px;padding:14px;
  font-family:'Segoe UI',Helvetica,Arial,sans-serif;color:#dbdee1;margin-top:10px}
.pcard{background:#232428;border-radius:20px;overflow:hidden;
  font-family:'Segoe UI',Helvetica,Arial,sans-serif;color:#dbdee1;max-width:380px;
  margin:0 auto;text-align:left;box-shadow:0 18px 40px rgba(36,20,48,.35)}
.pbanner{height:96px;background:linear-gradient(135deg,#3b1470,#9333ea);
  background-size:cover;background-position:center}
.pbody{padding:0 16px 16px}
.pava-wrap{position:relative;width:84px;margin-top:-42px}
.pava{width:84px;height:84px;border-radius:50%;border:6px solid #232428;background:#5865f2;
  object-fit:cover;display:flex;align-items:center;justify-content:center;
  font-size:2rem;color:#fff;overflow:hidden}
.pava img{width:100%;height:100%;object-fit:cover}
.pdot{position:absolute;right:2px;bottom:4px;width:22px;height:22px;border-radius:50%;
  border:4px solid #232428;background:#f23f43}
.pname{color:#f2f3f5;font-weight:700;font-size:1.25rem;line-height:1.25;margin-top:8px;word-wrap:break-word}
.pname img.emoji-bio{width:1em;height:1em;vertical-align:-0.12em;object-fit:contain;display:inline-block}
.pusername{color:#b5bac1;font-size:.88rem;margin-top:1px;word-wrap:break-word}
.pact{color:#b5bac1;font-size:.9rem;margin-top:4px;min-height:24px;
  display:flex;align-items:center;gap:6px;line-height:1.35;word-wrap:break-word}
.pact:empty{min-height:0;margin-top:0}
.pact img.emoji-bio{width:22px;height:22px;flex:none;object-fit:contain;display:block}
.pbio{white-space:pre-wrap;font-size:.95rem;margin-top:10px;line-height:1.45;word-wrap:break-word}
.pbio img.emoji-bio{width:1.45em;height:1.45em;vertical-align:-0.35em;
  object-fit:contain;display:inline-block}
.pbio h1,.pbio h2,.pbio h3{margin:.25em 0;color:#f2f3f5;font-family:inherit;font-style:normal}
.pbio h1{font-size:1.35em}.pbio h2{font-size:1.18em}.pbio h3{font-size:1.05em}
.pbio blockquote{margin:.3em 0;padding-left:10px;border-left:3px solid #4e5058;color:#dbdee1}
.pbio .subtexto{font-size:.78em;color:#b5bac1}
.pbio code{background:#1e1f22;border-radius:4px;padding:1px 4px;
  font-family:Consolas,monospace;font-size:.9em}
.pbio .spoiler{background:#1e1f22;color:transparent;border-radius:4px;padding:0 3px;cursor:pointer}
.pbio .spoiler.aberto{color:inherit}

/* ---- cartão de boas-vindas (prévia) ---- */
.wcard{position:relative;aspect-ratio:2/1;width:100%;max-width:560px;border-radius:18px;
  overflow:hidden;margin-top:8px;color:#fff;
  background:linear-gradient(135deg,#2a0a4a 0%,#6d28d9 55%,#d946ef 130%);
  background-size:cover;background-position:center;
  display:flex;flex-direction:row;align-items:center;justify-content:flex-start;gap:5%;
  text-align:left;font-family:'Segoe UI',Helvetica,Arial,sans-serif;padding:4% 6%;
  box-shadow:0 16px 38px rgba(58,32,96,.35)}
.wcard:before{content:"";position:absolute;inset:0;background:rgba(0,0,0,.28)}
.wcard>*{position:relative;z-index:1;text-shadow:0 2px 10px rgba(0,0,0,.75);max-width:100%}
.wcard-textos{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}
.wcard-cima{font-size:clamp(1.5rem,6vw,2.6rem);font-weight:800;line-height:1.05;word-wrap:break-word}
.wcard-foto{width:clamp(64px,16vw,104px);height:clamp(64px,16vw,104px);border-radius:50%;
  border:3px solid #fff;background:#5865f2;display:flex;align-items:center;
  justify-content:center;font-size:clamp(1.8rem,5vw,2.8rem);
  box-shadow:0 6px 22px rgba(0,0,0,.55);flex:none;box-sizing:border-box}
.wcard-nome{font-size:clamp(1.15rem,4vw,1.7rem);font-weight:700;line-height:1.1;word-wrap:break-word}
.wcard-baixo{font-size:clamp(.85rem,2.8vw,1.1rem);line-height:1.2;word-wrap:break-word}
.dtexto{white-space:pre-wrap;word-wrap:break-word;font-size:.95rem;line-height:1.4;margin-top:2px}
#aba-bemvindos input[type=range]{accent-color:var(--violeta)}
.varchips{display:flex;gap:7px;overflow-x:auto;padding:8px 2px 2px;
  scrollbar-width:none;-webkit-overflow-scrolling:touch}
.varchips::-webkit-scrollbar{display:none}
.varchip{flex:0 0 auto;background:var(--lavanda);color:var(--violeta);
  border:1px solid var(--lavanda-2);border-radius:999px;padding:8px 13px;min-height:40px;
  font-family:inherit;font-size:.8rem;font-weight:700;cursor:pointer;white-space:nowrap}
.varchip:active{background:var(--violeta);color:#fff}
.bv-sticky{position:sticky;top:142px;z-index:15;background:rgba(255,253,248,.97);
  border:1px solid var(--linha);border-radius:18px;padding:8px 10px;margin:10px 0;
  box-shadow:var(--sombra);max-height:34vh;overflow-y:auto;overscroll-behavior:contain}
.bv-sticky .prev-label{margin:0 0 4px;font-size:.68rem;letter-spacing:.08em}
.selo-exemplo{background:var(--lavanda);color:var(--violeta);
  border:1px solid var(--lavanda-2);border-radius:999px;padding:1px 8px;
  font-size:.62rem;letter-spacing:0;text-transform:none}
.bv-sticky .discord{padding:6px 8px;border-radius:12px;box-shadow:none}
.bv-sticky .discord .chan{margin-bottom:4px;font-size:.7rem}
.bv-sticky .davatar{width:22px;height:22px;font-size:.7rem}
.bv-sticky .dmsg{gap:6px}
.bv-sticky .dname{font-size:.82rem}
.bv-sticky .dtime{display:none}
.bv-sticky .embed{padding:6px 8px;margin-top:3px;gap:8px}
.bv-sticky .embed .etitle{font-size:.82rem;margin-bottom:2px}
.bv-sticky .embed .ethumb{width:36px;height:36px;font-size:.95rem}
.bv-sticky .embed .edesc{font-size:.76rem;line-height:1.3}
.bv-sticky .embed .efoot{font-size:.66rem;margin-top:4px}
.bv-sticky .wcard{max-width:172px;margin:4px auto 0;border-radius:12px;padding:6px 8px;gap:8px}
.bv-sticky .wcard-textos{overflow:hidden}
.bv-sticky .wcard-cima,.bv-sticky .wcard-nome,.bv-sticky .wcard-baixo{
  overflow-wrap:anywhere;word-break:break-word}
.bv-sticky .wcard-cima{display:-webkit-box;-webkit-line-clamp:2;
  -webkit-box-orient:vertical;overflow:hidden}
.bv-sticky .wcard-baixo{display:-webkit-box;-webkit-line-clamp:3;
  -webkit-box-orient:vertical;overflow:hidden}
.bv-sticky .wcard-cima{font-size:.84rem;line-height:1.05}
.bv-sticky .wcard-foto{width:42px;height:42px;font-size:1.2rem;border-width:3px}
.bv-sticky .wcard-nome{font-size:.78rem;line-height:1.1}
.bv-sticky .wcard-baixo{font-size:.64rem;line-height:1.15}
.bv-sticky .dtexto{font-size:.78rem;line-height:1.3;display:-webkit-box;
  -webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
#aba-bemvindos label{margin:12px 0 5px}
#aba-bemvindos textarea{min-height:64px}
#aba-bemvindos input,#aba-bemvindos textarea,#aba-bemvindos select,
#aba-bemvindos details.bloco,#aba-bemvindos label{scroll-margin-top:calc(34vh + 160px)}
#aba-bemvindos{padding-bottom:32vh}


/* ---- Perfil da bio pra baixo, estilo Discord (v30) ---- */
.dc-card{background:#232428;border-radius:20px;padding:16px;margin-top:14px;
  font-family:'Segoe UI',Helvetica,Arial,sans-serif;color:#dbdee1;
  box-shadow:0 14px 34px rgba(36,20,48,.28);text-align:left}
.dc-card label{color:#b5bac1;font-size:.78rem;font-weight:800;
  letter-spacing:.06em;text-transform:uppercase;margin:16px 0 8px}
.dc-card label:first-child{margin-top:0}
.dc-card .editor-visual{background:#1e1f22;border:1.5px solid #3f4147;
  color:#dbdee1;border-radius:12px;padding:12px 13px}
.dc-card .editor-visual:focus{border-color:#5865f2;
  box-shadow:0 0 0 3px rgba(88,101,242,.35)}
.dc-card .editor-visual:empty:before{color:#6d6f78}
.dc-card .editor-barra button{background:#2b2d31;color:#dbdee1;
  border-color:#3f4147;min-width:38px;min-height:38px;border-radius:9px}
.dc-card .editor-barra select{background:#2b2d31;color:#dbdee1;
  border:1.5px solid #3f4147;border-radius:9px}
.dc-card .contador{color:#949ba4}
.dc-card input[type=text]{background:#1e1f22;border:1.5px solid #3f4147;
  color:#dbdee1;border-radius:12px}
.dc-presenca{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.dc-presenca button{display:flex;align-items:center;gap:9px;background:#2b2d31;
  border:2px solid transparent;border-radius:12px;padding:12px;
  font-family:inherit;font-size:.95rem;font-weight:600;color:#dbdee1;
  cursor:pointer;min-height:50px;text-align:left}
.dc-presenca button .dc-dot{width:15px;height:15px;border-radius:50%;flex:none}
.dc-presenca button.ativo{border-color:#5865f2;background:#313338;color:#fff}
.dc-presenca button:active{background:#3a3c42}
.dc-frase{display:flex;gap:8px;align-items:stretch}
.dc-frase .editor-visual{flex:1;min-height:50px;display:flex;align-items:center}
.dc-emoji-btn{flex:0 0 52px;width:52px;background:#2b2d31;
  border:1.5px solid #3f4147;border-radius:12px;cursor:pointer;
  display:flex;align-items:center;justify-content:center;font-size:1.5rem}
.dc-emoji-btn img{width:30px;height:30px;object-fit:contain}
.dc-emoji-btn:active{background:#3a3c42}
.dc-tirar{flex:0 0 44px;width:44px;background:#2b2d31;
  border:1.5px solid #3f4147;border-radius:12px;color:#f23f43;
  font-size:1.15rem;font-weight:800;cursor:pointer}
.dc-tirar:disabled{opacity:.3;cursor:default}
.dc-card .emoji-status-painel{background:#2b2d31;border-color:#3f4147;
  box-shadow:none}
.dc-card .emoji-status-painel .es-busca{background:#1e1f22;
  border:1.5px solid #3f4147;color:#dbdee1;border-radius:12px}
.dc-card .hint{color:#949ba4}
.dc-card .es-secao{color:#b5bac1}
.dc-card .emoji-status-grade button{background:#313338;border-color:#3f4147}
.dc-card .emoji-status-grade button:active,
.dc-card .emoji-status-grade button.escolhido{border-color:#5865f2;
  background:#3a3c42}
.dc-card .emoji-sugestoes button{background:#313338;color:#dbdee1;
  border-color:#3f4147}

/* ---- emojis / editor / recorte ---- */
.emoji-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));
  gap:10px;margin-top:12px}
.emoji-item{background:#fff;border:1px solid var(--linha);border-radius:18px;
  padding:12px 6px;text-align:center}
.emoji-item img{width:48px;height:48px;object-fit:contain}
.emoji-item .enome{font-size:.72rem;color:var(--tinta-2);word-break:break-all;
  margin:6px 0 2px;line-height:1.25}
.emoji-item .eserv{font-size:.64rem;color:var(--muted);word-break:break-word}
.emoji-item .eanim{color:var(--violeta);font-size:.64rem;font-weight:800}
.emoji-item button{width:100%;margin-top:7px;background:var(--lavanda);
  color:var(--violeta);border:1px solid var(--lavanda-2);border-radius:999px;
  padding:8px 4px;font-family:inherit;font-size:.74rem;font-weight:700;cursor:pointer}
.emoji-item button:active{background:var(--violeta);color:#fff}
.fig-grid{grid-template-columns:repeat(auto-fill,minmax(128px,1fr))}
.fig-grid .emoji-item img{width:96px;height:96px}
.emoji-status-grade{display:flex;gap:7px;overflow-x:auto;padding:8px 2px;
  scrollbar-width:none;-webkit-overflow-scrolling:touch}
.emoji-status-grade::-webkit-scrollbar{display:none}
.emoji-status-grade button{flex:0 0 auto;background:#fff;border:1.5px solid var(--linha);
  border-radius:16px;padding:7px;cursor:pointer}
.emoji-status-grade button:active,.emoji-status-grade button.escolhido{
  border-color:var(--violeta);background:#f3ecff}
.emoji-status-grade img{width:34px;height:34px;object-fit:contain;display:block}
.emoji-status-grade.buscando{flex-wrap:wrap;overflow-x:hidden;overflow-y:auto;max-height:264px}
.emoji-status-grade button .enome-status{display:block;font-size:.62rem;color:var(--tinta-2);
  max-width:66px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:2px}
.emoji-status-grade button .eorigem-status{display:block;font-size:.58rem;color:var(--muted);
  max-width:66px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* Seletor de emoji do status, estilo tabelinha do Discord */
.emoji-status-linha{display:flex;gap:8px;align-items:stretch;margin-top:2px}
.emoji-status-atual{flex:1;display:flex;align-items:center;gap:10px;background:#fff;
  border:1.5px solid var(--lavanda-2);border-radius:16px;padding:10px 14px;
  font-family:inherit;font-size:1rem;font-weight:700;color:var(--tinta);cursor:pointer;
  min-height:54px;text-align:left}
.emoji-status-atual .es-emoji{display:flex;align-items:center;justify-content:center;
  width:34px;height:34px;font-size:1.55rem;flex:0 0 auto}
.emoji-status-atual .es-emoji img{width:32px;height:32px;object-fit:contain}
.emoji-status-atual .es-nome{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.emoji-status-tirar{background:#fff;border:1.5px solid var(--lavanda-2);border-radius:16px;
  padding:10px 16px;font-family:inherit;font-size:.95rem;font-weight:700;
  color:#b3261e;cursor:pointer;min-height:54px}
.emoji-status-tirar:disabled{opacity:.35;cursor:default}
.emoji-status-painel{margin-top:10px;background:#fff;border:1.5px solid var(--lavanda-2);
  border-radius:20px;padding:14px;box-shadow:0 10px 28px rgba(64,32,96,.12)}
.emoji-status-painel .es-busca{margin-top:0}
.es-secao{font-size:.8rem;font-weight:800;color:var(--tinta-2);margin:14px 2px 4px;
  text-transform:uppercase;letter-spacing:.04em}
.emoji-status-grade.es-grade{flex-wrap:wrap;overflow-x:hidden;overflow-y:auto;
  max-height:300px;align-content:flex-start}
.emoji-status-grade.es-grade button{width:52px;min-height:52px;display:flex;
  flex-direction:column;align-items:center;justify-content:center}
.emoji-status-grade.es-grade button .es-comum{font-size:1.7rem;line-height:1.15}
.recorte{margin:12px 0 4px}
.recorte-palco{position:relative;overflow:hidden;border-radius:20px;background:#efe8f8;
  border:1.5px solid var(--lavanda-2);touch-action:none;cursor:grab;
  user-select:none;-webkit-user-select:none;margin:0 auto}
.recorte-palco.foto{width:min(280px,80vw);aspect-ratio:1/1}
.recorte-palco.banner{width:100%;aspect-ratio:3/1}
.recorte-palco img{position:absolute;left:0;top:0;max-width:none;pointer-events:none;
  transform-origin:0 0}
.recorte-mascara{position:absolute;inset:0;pointer-events:none;
  border:2px solid rgba(255,255,255,.9);border-radius:20px}
.recorte-mascara.circulo{border-radius:50%;box-shadow:0 0 0 999px rgba(36,20,48,.45)}
.recorte input[type=range]{accent-color:var(--violeta)}
.editor-barra{display:flex;gap:7px;overflow-x:auto;padding:8px 2px 4px;
  scrollbar-width:none;-webkit-overflow-scrolling:touch}
.editor-barra::-webkit-scrollbar{display:none}
.editor-barra button{flex:0 0 auto;min-width:42px;min-height:42px;background:#fff;
  color:var(--tinta);border:1.5px solid var(--lavanda-2);border-radius:13px;
  padding:8px 11px;font-family:inherit;font-size:.92rem;cursor:pointer}
.editor-barra button:active{background:var(--violeta);color:#fff}
.editor-barra button:disabled{opacity:.38;cursor:default}
.editor-barra select{flex:0 0 auto;width:auto;padding:8px 11px;font-size:.92rem}
.contador{text-align:right;color:var(--muted);font-size:.8rem;margin-top:5px}
.contador.estourou{color:#b3261e;font-weight:800}
.emoji-sugestoes{display:none;gap:7px;overflow-x:auto;padding:8px 2px;
  scrollbar-width:none;-webkit-overflow-scrolling:touch}
.emoji-sugestoes::-webkit-scrollbar{display:none}
.emoji-sugestoes button{flex:0 0 auto;display:flex;align-items:center;gap:7px;
  background:#fff;color:var(--tinta);border:1.5px solid var(--lavanda-2);
  border-radius:999px;padding:7px 12px 7px 8px;font-family:inherit;
  font-size:.82rem;font-weight:700;cursor:pointer}
.emoji-sugestoes img{width:26px;height:26px;object-fit:contain}
.editor-visual{width:100%;background:#fff;border:1.5px solid var(--lavanda-2);
  color:var(--tinta);border-radius:16px;padding:14px 15px;font-size:1rem;
  font-family:inherit;line-height:1.5;white-space:pre-wrap;word-wrap:break-word;
  overflow-wrap:anywhere;outline:none;cursor:text}
.editor-visual:focus{border-color:var(--violeta);
  box-shadow:0 0 0 4px rgba(139,92,246,.22)}
#editor-f-bio{min-height:98px}
#editor-f-atividade{min-height:50px}
.editor-visual:empty:before{content:attr(data-placeholder);color:#a894bd;pointer-events:none}
.editor-visual img.emoji-editor{width:1.45em;height:1.45em;vertical-align:-0.32em;
  object-fit:contain;margin:0 1px}

/* ---- aba Servidores: lista simples ---- */
.srv-lista{display:grid;gap:10px;margin-top:14px}
.srv-item{display:flex;gap:13px;align-items:center;background:#fffefb;
  border:1.5px solid var(--linha);border-radius:18px;padding:14px 16px}
.srv-icone{width:52px;height:52px;flex:none;border-radius:50%;
  object-fit:cover;background:var(--lavanda);display:flex;
  align-items:center;justify-content:center;font-size:1.4rem}
.srv-nome{font-weight:800;color:var(--tinta);font-size:1.02rem;
  overflow-wrap:anywhere}
.srv-meta{color:var(--muted);font-size:.88rem;line-height:1.5;margin-top:2px;
  overflow-wrap:anywhere}
.srv-vazio{color:var(--muted);text-align:center;padding:22px 10px;
  font-size:.95rem;line-height:1.55}

/* ---- aba Comandos: utilitários x administrativos ---- */
.cmd-busca{margin-top:14px}
.cmd-lista{display:grid;gap:10px;margin-top:14px}
.cmd-item{background:#fffefb;border:1.5px solid var(--linha);border-radius:18px;
  padding:15px 16px}
.cmd-nomes{display:flex;flex-wrap:wrap;gap:7px;align-items:center}
.cmd-nomes code{background:var(--lavanda);color:var(--tinta);border-radius:9px;
  padding:4px 9px;font-size:.92rem;font-weight:800;
  font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.cmd-selo{margin-left:auto;background:linear-gradient(135deg,var(--violeta),var(--rosa));
  color:#fff;border-radius:999px;padding:4px 11px;font-size:.74rem;
  font-weight:800;letter-spacing:.06em;text-transform:uppercase;white-space:nowrap}
.cmd-desc{color:var(--tinta-2);font-size:.94rem;line-height:1.5;margin-top:9px}
.cmd-ex{color:var(--muted);font-size:.86rem;line-height:1.5;margin-top:6px}
.cmd-ex code{background:#f3ecff;color:var(--violeta);border-radius:7px;
  padding:2px 7px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.cmd-vazio{display:none;color:var(--muted);text-align:center;padding:22px 10px;
  font-size:.95rem}
.cmd-cores-box{background:#fffefb;border:1.5px solid var(--linha);
  border-radius:18px;padding:15px 16px;margin-top:14px}
.cmd-cores-box .btn{margin-top:12px}

@media(min-width:700px){
  .tabs{grid-template-columns:repeat(8,1fr)}
  .tabs button{font-size:.86rem;padding:12px 2px}
  .bv-sticky{top:96px}
  #aba-bemvindos input,#aba-bemvindos textarea,#aba-bemvindos select,
  #aba-bemvindos details.bloco,#aba-bemvindos label{scroll-margin-top:calc(34vh + 112px)}
}
@media(max-width:560px){
  .wrap{padding:16px 12px 124px}
  .card{padding:20px 16px;border-radius:22px}
  h1{font-size:2.15rem}
  .monograma{width:50px;height:50px}
  .monograma span{font-size:1.65rem}
  .sub{font-size:.72rem;letter-spacing:.16em}
  .aba-desc{margin-left:0}
  .grupo-desc{margin-left:0}
  .tabs{top:6px;padding:6px;gap:6px;border-radius:18px}
  .tabs button{font-size:.86rem;padding:11px 3px;min-height:50px;border-radius:13px}
  .bv-sticky{top:132px}
  .login{margin-top:6vh}
  .login h1{font-size:2.8rem}
}
@media(prefers-reduced-motion:reduce){
  *{transition:none!important;animation:none!important;scroll-behavior:auto!important}
}
"""


STATUS_OPTIONS = [
    ("online", "🟢 Online"),
    ("idle", "🟡 Ausente"),
    ("dnd", "🔴 Não perturbe"),
    ("invisible", "⚫ Invisível"),
    ("streaming", "🟣 Transmitindo (Twitch)"),
]

# Aba Funções: só o que é função dela pra qualquer servidor. Moderação
# mora na aba Moderação; avisos de terceiros/servidor novo são coisa do
# dono (ela resolve no privado dele) e não aparecem no site — salvar
# aqui nunca desliga esses avisos nem apaga a config deles.
FUNCOES = [
    ("ia", "Inteligência artificial", "Ela conversa e responde como gente"),
    ("voz_call", "Voz na call", "Ela fala por voz dentro da call"),
]


def page(title, body, idioma="pt"):
    lang = "en" if normalizar_idioma(idioma) == "en" else "pt-BR"
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#f6f1e7">
<meta name="clair-site-version" content="{VERSAO_SITE}"><!-- clair-site {VERSAO_SITE} -->
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><div class="wrap">{body}</div></body></html>"""


def login_page(erro="", idioma="pt"):
    en = normalizar_idioma(idioma) == "en"
    msg = f'<div class="msg err">{html.escape(erro)}</div>' if erro else ""
    body = f"""
    <div class="login">
      <div class="masthead"><div class="monograma"><span>C</span></div>
      <div class="masthead-txt"><h1>Clair<span class="ponto">.</span></h1>
      <div class="sub">{TRADUCOES_SITE["painel da filha de sxsmi"] if en else "painel da filha de sxsmi"}</div></div></div>
      {msg}
      <form method="post" action="/login" class="card">
        <label for="senha">{"Password" if en else "Senha"}</label>
        <input type="text" id="senha" name="senha" autocomplete="current-password"
               style="-webkit-text-security:disc" required autofocus>
        <div style="height:16px"></div>
        <button class="btn" type="submit">{"Log in" if en else "Entrar"}</button>
      </form>
    </div>"""
    return page("Clair — log in" if en else "Clair — entrar", body, idioma)


def esc(v):
    return html.escape(str(v), quote=True)

# JS do editor da bio/status (string comum, fora do f-string da página):
# prévia markdown, :nome: vira emoji, fontes Unicode, autocomplete.
EDITOR_JS = r"""
    var PUBLICOS_POR_NOME = {}, PUBLICOS_BUSCANDO = {};
    function normNomeEmoji(n){
      return (n||"").toLowerCase().normalize("NFD")
        .replace(/[\\u0300-\\u036f]/g,"").replace(/[^a-z0-9]+/g,"_")
        .replace(/^_+|_+$/g,"");
    }
    function catalogoPorNome(){
      var mapa = {};
      ((typeof EMOJIS_ESTADO!=="undefined"&&EMOJIS_ESTADO.emojis)||[])
        .forEach(function(x){
          var n = normNomeEmoji(x.nome);
          if(n && !mapa[n]) mapa[n] = x;
        });
      return mapa;
    }
    function itemEmojiPorNome(nome){
      var n = normNomeEmoji(nome);
      return catalogoPorNome()[n] || PUBLICOS_POR_NOME[n] || null;
    }
    function imgEmojiHtml(url, nome){
      // Emoji que não existe mais: cai pra :nome: limpo, sem imagem
      // quebrada nem ícone torto na prévia.
      return '<img class="emoji-bio" src="'+escHtml(url)+'" alt=":'+
        escHtml(nome||"emoji")+':" title=":'+escHtml(nome||"emoji")+':"'+
        ' onerror="this.replaceWith(document.createTextNode(this.alt))">';
    }
    function escolherPublico(itens, nome){
      var n = normNomeEmoji(nome);
      var candidatos = (itens||[]).filter(function(x){
        var t = normNomeEmoji(x.nome);
        return t===n || ("_"+t+"_").indexOf("_"+n+"_")>=0;
      });
      candidatos.sort(function(a,b){
        var ea = normNomeEmoji(a.nome)===n ? 0 : 1;
        var eb = normNomeEmoji(b.nome)===n ? 0 : 1;
        return ea-eb || (b.faves||0)-(a.faves||0);
      });
      return candidatos[0] || null;
    }
    function buscarPublicoPorNome(nome){
      var n = normNomeEmoji(nome);
      if(!n || PUBLICOS_POR_NOME[n] || PUBLICOS_BUSCANDO[n]) return;
      PUBLICOS_BUSCANDO[n] = true;
      fetch("/api/emojis/publicos?q="+encodeURIComponent(n),
            {credentials:"same-origin"})
        .then(function(r){return r.json()})
        .then(function(d){
          (d.itens||[]).forEach(function(x){
            var t = normNomeEmoji(x.nome);
            if(t && !PUBLICOS_POR_NOME[t]) PUBLICOS_POR_NOME[t] = x;
          });
          var escolhido = escolherPublico(d.itens, n);
          if(escolhido) PUBLICOS_POR_NOME[n] = escolhido;
        })
        .catch(function(){})
        .then(function(){delete PUBLICOS_BUSCANDO[n];
          if(typeof converterEmojisPendentes==="function")
            converterEmojisPendentes();
          atualizar();});
    }
    function garantirPublicos(texto){
      var re = /:([A-Za-z0-9_]{2,32}):/g, m;
      while((m = re.exec(texto||"")) !== null){
        if(!itemEmojiPorNome(m[1])) buscarPublicoPorNome(m[1]);
      }
    }
    function renderInlineBio(t){
      var tokens = [];
      function token(html){
        tokens.push(html);
        return "\uE000"+(tokens.length-1)+"\uE001";
      }
      t = String(t||"");
      t = t.replace(/<(a)?:([A-Za-z0-9_]+):(\d+)>/g,
        function(tudo, animado, nome, id){
          return token(imgEmojiHtml(
            "https://cdn.discordapp.com/emojis/"+id+
            (animado?".gif":".png")+"?size=64", nome));
        });
      t = t.replace(/(^|[^<]):([A-Za-z0-9_]{2,32}):(?!\d+>)/g,
        function(tudo, antes, nome){
          var item = itemEmojiPorNome(nome);
          return antes + (item ? token(imgEmojiHtml(item.url, nome))
                               : ":"+nome+":");
        });
      t = t.replace(/`([^`\n]+)`/g, function(tudo, codigo){
        return token("<code>"+escHtml(codigo)+"</code>");
      });
      t = t.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g,
        function(tudo, rotulo, url){
          return token('<a href="'+escHtml(url)+'" target="_blank" '+
            'rel="noopener">'+escHtml(rotulo)+"</a>");
        });
      t = escHtml(t);
      t = t.replace(/\|\|([^|]+)\|\|/g,
        '<span class="spoiler" title="toca pra revelar">$1</span>');
      t = t.replace(/\*\*\*([^*]+)\*\*\*/g, "<b><i>$1</i></b>");
      t = t.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
      t = t.replace(/__([^_]+)__/g, "<u>$1</u>");
      t = t.replace(/~~([^~]+)~~/g, "<s>$1</s>");
      t = t.replace(/\*([^*\n]+)\*/g, "<i>$1</i>");
      t = t.replace(/(^|[^A-Za-z0-9])_([^_\n]+)_(?![A-Za-z0-9])/g,
        "$1<i>$2</i>");
      t = t.replace(/\uE000(\d+)\uE001/g, function(tudo, i){
        return tokens[parseInt(i,10)] || "";
      });
      return t;
    }
    function renderBioHtml(t){
      garantirPublicos(t);
      return String(t||"").split("\n").map(function(linha){
        var m;
        if((m = linha.match(/^(#{1,3})\s+(.*)$/)))
          return "<h"+m[1].length+">"+renderInlineBio(m[2])+
                 "</h"+m[1].length+">";
        if((m = linha.match(/^>\s?(.*)$/)))
          return "<blockquote>"+renderInlineBio(m[1])+"</blockquote>";
        if((m = linha.match(/^-#\s+(.*)$/)))
          return '<div class="subtexto">'+renderInlineBio(m[1])+"</div>";
        return renderInlineBio(linha);
      }).join("<br>");
    }
    function emojiVisivelStatus(v){
      // O Discord ignora o campo emoji na presença de bot: ao lado da
      // frase só aparece emoji comum dentro do texto. Emoji
      // personalizado vira o comum mais parecido (igual ao bot).
      v = (v||"").trim(); if(!v) return "";
      var m = v.match(/^<a?:([A-Za-z0-9_]+):\d+>$/) ||
              v.match(/^:([A-Za-z0-9_]{2,32}):$/);
      if(!m) return v;
      var nome = normNomeEmoji(m[1]);
      var mapa = [[["pepe","frog","sapo","kawaii"],"🐸"],
        [["cat","gato","neko","kitty"],"🐱"],
        [["dog","cachorro","puppy"],"🐶"],
        [["bunny","rabbit","coelho"],"🐰"],[["bear","urso"],"🐻"],
        [["panda"],"🐼"],[["fox","raposa"],"🦊"],
        [["heart","coracao","love","amor"],"❤️"],
        [["fire","fogo","flame"],"🔥"],[["star","estrela"],"⭐"],
        [["moon","lua"],"🌙"],[["sun","sol"],"☀️"],
        [["skull","caveira"],"💀"],[["devil","demon","diabo"],"😈"],
        [["angel","anjo"],"😇"],[["cry","chor","sad","triste"],"😢"],
        [["laugh","kkk","haha","risada"],"😂"],
        [["angry","raiva","bravo"],"😡"],[["sleep","sono","dorm"],"😴"],
        [["music","musica"],"🎵"],[["game","jogo"],"🎮"],
        [["flower","flor","rosa","rose"],"🌸"],
        [["butterfly","borboleta"],"🦋"],[["ghost","fantasma"],"👻"],
        [["crown","coroa"],"👑"],[["sparkle","brilho"],"✨"]];
      for(var i=0;i<mapa.length;i++){
        for(var j=0;j<mapa[i][0].length;j++){
          if(nome.indexOf(mapa[i][0][j])>=0) return mapa[i][1];
        }
      }
      return "🖤";
    }
    function primeiroEmojiAtividade(texto){
      // :nome:/código no texto de atividade vira o emoji do status.
      var m = String(texto||"").match(
        /<a?:[A-Za-z0-9_]+:\d+>|(?<!<):[A-Za-z0-9_]{2,32}:(?!\d+>)/);
      if(!m) return {emoji:"", texto:String(texto||"")};
      var resto = (texto.slice(0,m.index)+" "+
                   texto.slice(m.index+m[0].length))
                  .replace(/\s+/g," ").trim();
      return {emoji:m[0], texto:resto};
    }
    function emojiValorHtml(v){
      v = (v||"").trim(); if(!v) return "";
      var m = v.match(/^<(a)?:([A-Za-z0-9_]+):(\d+)>$/);
      if(m) return imgEmojiHtml("https://cdn.discordapp.com/emojis/"+
        m[3]+(m[1]?".gif":".png")+"?size=64", m[2])+" ";
      m = v.match(/^:([A-Za-z0-9_]{2,32}):$/);
      if(m){
        garantirPublicos(v);
        var item = itemEmojiPorNome(m[1]);
        return item ? imgEmojiHtml(item.url, m[1])+" "
                    : escHtml(v)+" ";
      }
      return escHtml(v)+" ";
    }
    function tamanhoBioEstimado(t){
      var mapa = catalogoPorNome(), total = String(t||"").length;
      String(t||"").replace(/(^|[^<]):([A-Za-z0-9_]{2,32}):(?!\d+>)/g,
        function(tudo, antes, nome){
          var item = mapa[normNomeEmoji(nome)];
          total += (item && item.codigo ? item.codigo.length : 34)
                   - (nome.length+2);
          return tudo;
        });
      return total;
    }
    function atualizarContadores(){
      var bio = $("f-bio"), cb = $("contador-bio");
      if(bio && cb){
        var n = tamanhoBioEstimado(bio.value.trim());
        cb.textContent = n+((typeof idiomaSiteAtual==="function"&&idiomaSiteAtual()==="en")?" / 190 characters":" / 190 caracteres")+
          (n>190 ? " — passou do limite da bio!" : "");
        cb.className = "contador"+(n>190 ? " estourou" : "");
      }
      var at = $("f-atividade"), ca = $("contador-atividade");
      if(at && ca){
        var limpo = primeiroEmojiAtividade(at.value).texto;
        ca.textContent = limpo.length+((typeof idiomaSiteAtual==="function"&&idiomaSiteAtual()==="en")?" / 128 characters":" / 128 caracteres")+
          (limpo.length>128 ? " — passou do limite do status!" : "");
        ca.className = "contador"+(limpo.length>128 ? " estourou" : "");
      }
    }
    // Fontes estilizadas via caracteres Unicode (funcionam na bio e
    // no status, porque não dependem de markdown).
    function mapaFonte(inicioMai, inicioMin, excecoes, inicioDig){
      var mapa = {};
      for(var i=0;i<26;i++){
        mapa[String.fromCharCode(65+i)] =
          String.fromCodePoint(inicioMai+i);
        mapa[String.fromCharCode(97+i)] =
          String.fromCodePoint(inicioMin+i);
      }
      if(inicioDig) for(var d=0;d<10;d++)
        mapa[String(d)] = String.fromCodePoint(inicioDig+d);
      Object.keys(excecoes||{}).forEach(function(k){
        mapa[k] = excecoes[k];
      });
      return mapa;
    }
    var FONTES = {
      cursivo: mapaFonte(0x1D49C, 0x1D4B6,
        {B:"ℬ",E:"ℰ",F:"ℱ",H:"ℋ",I:"ℐ",L:"ℒ",M:"ℳ",R:"ℛ",
         e:"ℯ",g:"ℊ",o:"ℴ"}),
      gotico: mapaFonte(0x1D504, 0x1D51E,
        {C:"ℭ",H:"ℌ",I:"ℑ",R:"ℜ",Z:"ℨ"}),
      negrito: mapaFonte(0x1D400, 0x1D41A, {}, 0x1D7CE),
      italico: mapaFonte(0x1D434, 0x1D44E, {h:"ℎ"}),
      mono: mapaFonte(0x1D670, 0x1D68A, {}, 0x1D7F6)
    };
    (function(){
      var pequeno = "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘꞯʀꜱᴛᴜᴠᴡxʏᴢ", mapa = {};
      for(var i=0;i<26;i++){
        mapa[String.fromCharCode(65+i)] = pequeno[i];
        mapa[String.fromCharCode(97+i)] = pequeno[i];
      }
      FONTES.pequeno = mapa;
    })();
    function aplicarFonteTexto(texto, estilo){
      var mapa = FONTES[estilo]; if(!mapa) return texto;
      return String(texto||"").normalize("NFD").split("")
        .map(function(c){return mapa[c] || c}).join("");
    }
    // ----- Editor visual: emoji inteiro (imagem) dentro da caixa -----
    // Por trás, o campo escondido guarda o texto/código de verdade
    // (:nome: ou <:nome:id>); na caixa ele aparece como imagem.
    var SELECAO_EDITOR = {};
    function editorDoCampo(campo){
      return document.getElementById("editor-"+campo.id);
    }
    function serializarNo(no, saida){
      if(no.nodeType===3){saida.push(no.nodeValue); return;}
      if(no.nodeType!==1) return;
      var tag = no.tagName;
      if(tag==="IMG"){saida.push(no.dataset.valor||no.alt||""); return;}
      if(tag==="BR"){saida.push("\n"); return;}
      var bloco = (tag==="DIV"||tag==="P");
      if(bloco && saida.length && saida[saida.length-1]!=="\n")
        saida.push("\n");
      Array.prototype.forEach.call(no.childNodes,function(filho){
        serializarNo(filho,saida);
      });
    }
    function serializarEditor(editor){
      var saida = [];
      Array.prototype.forEach.call(editor.childNodes,function(filho){
        serializarNo(filho,saida);
      });
      return saida.join("").replace(/\n+$/,"");
    }
    function offsetDoPonto(editor, no, desloc){
      var total = 0, achou = false;
      function andar(atual){
        if(achou) return;
        if(atual===no){
          if(atual.nodeType===3) total += desloc;
          else{
            for(var i=0;i<desloc && i<atual.childNodes.length;i++){
              var parte=[]; serializarNo(atual.childNodes[i],parte);
              total += parte.join("").length;
            }
          }
          achou = true; return;
        }
        if(atual.nodeType===3){total += atual.nodeValue.length; return;}
        if(atual.nodeType!==1) return;
        if(atual.tagName==="IMG"){
          total += (atual.dataset.valor||atual.alt||"").length; return;
        }
        if(atual.tagName==="BR"){total += 1; return;}
        Array.prototype.forEach.call(atual.childNodes,andar);
      }
      andar(editor);
      return total;
    }
    function offsetsSelecaoEditor(editor){
      var sel = window.getSelection();
      if(!sel || !sel.rangeCount) return null;
      var r = sel.getRangeAt(0);
      if(!editor.contains(r.startContainer)) return null;
      return {ini:offsetDoPonto(editor,r.startContainer,r.startOffset),
              fim:offsetDoPonto(editor,r.endContainer,r.endOffset)};
    }
    function definirCaretEditor(editor, ini, fim){
      var pontos = [], total = 0;
      function andar(no){
        if(no.nodeType===3){
          pontos.push({no:no,ini:total,fim:total+no.nodeValue.length,
                       texto:true});
          total += no.nodeValue.length; return;
        }
        if(no.nodeType!==1) return;
        if(no.tagName==="IMG" || no.tagName==="BR"){
          var len = no.tagName==="BR" ? 1
            : (no.dataset.valor||no.alt||"").length;
          pontos.push({no:no,ini:total,fim:total+len,texto:false});
          total += len; return;
        }
        Array.prototype.forEach.call(no.childNodes,andar);
      }
      andar(editor);
      function ponto(offset){
        for(var i=0;i<pontos.length;i++){
          var pt = pontos[i];
          if(offset<=pt.fim){
            if(pt.texto)
              return {no:pt.no,desloc:Math.max(0,offset-pt.ini)};
            var pai = pt.no.parentNode;
            var idx = Array.prototype.indexOf.call(pai.childNodes,pt.no);
            return {no:pai,desloc:offset<=pt.ini ? idx : idx+1};
          }
        }
        return {no:editor,desloc:editor.childNodes.length};
      }
      try{
        var a = ponto(ini), b = ponto(fim==null?ini:fim);
        var range = document.createRange();
        range.setStart(a.no,a.desloc); range.setEnd(b.no,b.desloc);
        var sel = window.getSelection();
        sel.removeAllRanges(); sel.addRange(range);
      }catch(e){}
    }
    function imgEditorEl(token, url, nome){
      var img = document.createElement("img");
      img.className = "emoji-editor"; img.src = url;
      img.alt = ":"+nome+":"; img.title = ":"+nome+":";
      img.dataset.valor = token;
      img.setAttribute("contenteditable","false");
      img.draggable = false;
      return img;
    }
    function renderizarEditor(campo){
      var editor = editorDoCampo(campo); if(!editor) return;
      var texto = campo.value||"";
      garantirPublicos(texto);
      editor.innerHTML = "";
      var re = /<(a)?:([A-Za-z0-9_]+):(\d+)>|:([A-Za-z0-9_]{2,32}):/g;
      var ultimo = 0, m;
      function porTexto(trecho){
        trecho.split("\n").forEach(function(parte,i){
          if(i>0) editor.appendChild(document.createElement("br"));
          if(parte) editor.appendChild(document.createTextNode(parte));
        });
      }
      while((m = re.exec(texto)) !== null){
        var item = m[4] ? itemEmojiPorNome(m[4]) : null;
        if(m[4] && !item) continue; // desconhecido: fica :nome: por ora
        porTexto(texto.slice(ultimo,m.index));
        if(m[4]) editor.appendChild(imgEditorEl(m[0],item.url,m[4]));
        else editor.appendChild(imgEditorEl(m[0],
          "https://cdn.discordapp.com/emojis/"+m[3]+
          (m[1]?".gif":".png")+"?size=64", m[2]));
        ultimo = m.index+m[0].length;
      }
      porTexto(texto.slice(ultimo));
    }
    function sincronizarEditor(campo, converter){
      var editor = editorDoCampo(campo); if(!editor) return;
      var sel = offsetsSelecaoEditor(editor);
      campo.value = serializarEditor(editor);
      if(converter){
        // Qualquer :nome:/código conhecido na caixa vira imagem,
        // não só o colado no cursor (vale pra ditado e colar também).
        var temTexto = /<a?:[A-Za-z0-9_]+:\d+>/.test(editor.textContent);
        (campo.value||"").replace(/:([A-Za-z0-9_]{2,32}):/g,
          function(tudo,nome){
            if(itemEmojiPorNome(nome) &&
               editor.textContent.indexOf(tudo)>=0) temTexto = true;
            return tudo;
          });
        if(temTexto){
          renderizarEditor(campo);
          if(sel) definirCaretEditor(editor,sel.ini,sel.fim);
        }else if(sel){
          var antes = campo.value.slice(0,sel.ini);
          var m = antes.match(/:([A-Za-z0-9_]{2,32}):$/);
          if(m) buscarPublicoPorNome(m[1]);
        }
      }
      if(sel) SELECAO_EDITOR[campo.id] = sel;
      campo.dispatchEvent(new Event("input",{bubbles:true}));
    }
    function converterEmojisPendentes(){
      ["f-bio","f-atividade"].forEach(function(id){
        var campo = $(id); if(!campo) return;
        var editor = editorDoCampo(campo); if(!editor) return;
        var pendente = false;
        (campo.value||"").replace(/:([A-Za-z0-9_]{2,32}):/g,
          function(tudo,nome){
            if(itemEmojiPorNome(nome) &&
               editor.textContent.indexOf(tudo)>=0) pendente = true;
            return tudo;
          });
        if(!pendente) return;
        var sel = offsetsSelecaoEditor(editor);
        renderizarEditor(campo);
        if(sel && document.activeElement===editor)
          definirCaretEditor(editor,sel.ini,sel.fim);
      });
    }
    function iniciarEditoresVisuais(){
      ["f-bio","f-atividade"].forEach(function(id){
        var campo = $(id); if(!campo) return;
        var editor = editorDoCampo(campo); if(!editor) return;
        renderizarEditor(campo);
        editor.addEventListener("input",function(){
          sincronizarEditor(campo,true);
          atualizarSugestoes(campo);
        });
        editor.addEventListener("blur",function(){
          sincronizarEditor(campo,false);
          setTimeout(function(){fecharSugestoes(campo)},250);
        });
        editor.addEventListener("keydown",function(e){
          if(e.key!=="Enter" || e.isComposing) return;
          e.preventDefault();
          if(id==="f-atividade"){editor.blur(); return;}
          var sel = offsetsSelecaoEditor(editor) ||
                    SELECAO_EDITOR[id] ||
                    {ini:campo.value.length,fim:campo.value.length};
          substituirSelecao(campo,sel.ini,sel.fim,"\n",
                            sel.ini+1,sel.ini+1);
        });
        editor.addEventListener("paste",function(e){
          e.preventDefault();
          var texto = (e.clipboardData||window.clipboardData)
            .getData("text")||"";
          if(id==="f-atividade") texto = texto.replace(/\s*\n\s*/g," ");
          var sel = offsetsSelecaoEditor(editor) ||
                    SELECAO_EDITOR[id] ||
                    {ini:campo.value.length,fim:campo.value.length};
          substituirSelecao(campo,sel.ini,sel.fim,texto,
                            sel.ini+texto.length,sel.ini+texto.length);
        });
      });
      document.addEventListener("selectionchange",function(){
        ["f-bio","f-atividade"].forEach(function(id){
          var campo = $(id); if(!campo) return;
          var editor = editorDoCampo(campo); if(!editor) return;
          var sel = offsetsSelecaoEditor(editor);
          if(sel) SELECAO_EDITOR[id] = sel;
        });
      });
      // Botão da barra não rouba a seleção da caixa.
      document.querySelectorAll(".editor-barra button").forEach(
        function(b){
          b.addEventListener("mousedown",function(e){
            e.preventDefault();
          });
        });
    }
    function selecaoDoCampo(campo){
      var editor = editorDoCampo(campo);
      if(editor){
        var sel = offsetsSelecaoEditor(editor) ||
                  SELECAO_EDITOR[campo.id] ||
                  {ini:campo.value.length,fim:campo.value.length};
        return {ini:sel.ini,fim:sel.fim,
                texto:campo.value.slice(sel.ini,sel.fim)};
      }
      var ini = campo.selectionStart==null ? campo.value.length
                                           : campo.selectionStart;
      var fim = campo.selectionEnd==null ? ini : campo.selectionEnd;
      return {ini:ini, fim:fim, texto:campo.value.slice(ini,fim)};
    }
    function substituirSelecao(campo, ini, fim, novo, selIni, selFim){
      campo.value = campo.value.slice(0,ini)+novo+campo.value.slice(fim);
      var editor = editorDoCampo(campo);
      if(editor){
        renderizarEditor(campo);
        editor.focus();
        definirCaretEditor(editor,selIni,selFim);
        SELECAO_EDITOR[campo.id] = {ini:selIni,fim:selFim};
      }else{
        campo.focus();
        try{campo.setSelectionRange(selIni, selFim)}catch(e){}
      }
      campo.dispatchEvent(new Event("input",{bubbles:true}));
      atualizar();
    }
    function envolverSelecao(campo, antes, depois){
      var s = selecaoDoCampo(campo);
      var texto = s.texto || "texto";
      substituirSelecao(campo, s.ini, s.fim, antes+texto+depois,
        s.ini+antes.length, s.ini+antes.length+texto.length);
    }
    function transformarSelecao(campo, fn){
      var s = selecaoDoCampo(campo);
      var texto = s.texto || "texto";
      var novo = fn(texto);
      substituirSelecao(campo, s.ini, s.fim, novo,
        s.ini, s.ini+novo.length);
    }
    function prefixarLinhas(campo, prefixo){
      var s = selecaoDoCampo(campo);
      var iniLinha = campo.value.lastIndexOf("\n", s.ini-1)+1;
      var trecho = campo.value.slice(iniLinha, s.fim) || "texto";
      var novo = trecho.split("\n").map(function(l){
        return prefixo+l;
      }).join("\n");
      substituirSelecao(campo, iniLinha, s.fim, novo,
        iniLinha+prefixo.length, iniLinha+novo.length);
    }
    document.addEventListener("click", function(e){
      var b = e.target.closest("button[data-editor]");
      if(b){
        var campo = $(b.dataset.editor); if(!campo) return;
        var fmt = b.dataset.formato, atividade = campo.id==="f-atividade";
        if(atividade){
          // Status não renderiza markdown: vira Unicode de verdade.
          if(fmt==="negrito")
            transformarSelecao(campo,function(t){
              return aplicarFonteTexto(t,"negrito")});
          else if(fmt==="italico")
            transformarSelecao(campo,function(t){
              return aplicarFonteTexto(t,"italico")});
          else if(fmt==="codigo")
            transformarSelecao(campo,function(t){
              return aplicarFonteTexto(t,"mono")});
          else if(fmt==="sublinhado")
            transformarSelecao(campo,function(t){
              return t.split("").join("\u0332")+"\u0332"});
          else if(fmt==="riscado")
            transformarSelecao(campo,function(t){
              return t.split("").join("\u0336")+"\u0336"});
          return;
        }
        if(fmt==="negrito") envolverSelecao(campo,"**","**");
        else if(fmt==="italico") envolverSelecao(campo,"*","*");
        else if(fmt==="sublinhado") envolverSelecao(campo,"__","__");
        else if(fmt==="riscado") envolverSelecao(campo,"~~","~~");
        else if(fmt==="codigo") envolverSelecao(campo,"`","`");
        else if(fmt==="spoiler") envolverSelecao(campo,"||","||");
        else if(fmt==="citacao") prefixarLinhas(campo,"> ");
        else if(fmt==="titulo") prefixarLinhas(campo,"### ");
        else if(fmt==="subtexto") prefixarLinhas(campo,"-# ");
        return;
      }
      var bf = e.target.closest("button[data-fonte-aplicar]");
      if(bf){
        var campoF = $(bf.dataset.fonteAplicar); if(!campoF) return;
        var sel = document.querySelector(
          'select[data-fonte-select="'+bf.dataset.fonteAplicar+'"]');
        var estilo = sel ? sel.value : "cursivo";
        transformarSelecao(campoF,function(t){
          return aplicarFonteTexto(t,estilo)});
        return;
      }
      var sp = e.target.closest(".pbio .spoiler");
      if(sp) sp.classList.toggle("aberto");
    });
    // Autocomplete de :nome: nos campos do editor.
    var sugestoesTimer = null, sugestoesSeq = 0;
    function fecharSugestoes(campo){
      var caixa = $("sugestoes-"+campo.id);
      if(caixa){caixa.style.display="none"; caixa.innerHTML="";}
    }
    function mostrarSugestoes(campo, itens){
      var caixa = $("sugestoes-"+campo.id);
      if(!caixa) return;
      if(!itens.length){fecharSugestoes(campo); return;}
      caixa.innerHTML = itens.slice(0,10).map(function(x){
        var nome = normNomeEmoji(x.nome);
        return '<button type="button" data-sugestao="'+escHtml(nome)+
          '" data-campo="'+campo.id+'"><img src="'+escHtml(x.url)+
          '" alt="">:'+escHtml(nome)+":</button>";
      }).join("");
      caixa.style.display = "flex";
    }
    function atualizarSugestoes(campo){
      var editorSug = editorDoCampo(campo);
      var pos = editorSug
        ? ((offsetsSelecaoEditor(editorSug)||
            SELECAO_EDITOR[campo.id]||{}).fim)
        : campo.selectionStart;
      if(pos==null) pos = campo.value.length;
      var antes = campo.value.slice(0,pos);
      var m = antes.match(/:([A-Za-z0-9_]{1,32})$/);
      if(!m || antes.slice(0,m.index).slice(-1)==="<"){
        fecharSugestoes(campo); return;
      }
      var termo = normNomeEmoji(m[1]);
      var doCatalogo = ((typeof EMOJIS_ESTADO!=="undefined"&&
        EMOJIS_ESTADO.emojis)||[]).filter(function(x){
          return normNomeEmoji(x.nome).indexOf(termo)>=0;
        });
      mostrarSugestoes(campo, doCatalogo);
      if(termo.length<2) return;
      var seq = ++sugestoesSeq;
      if(sugestoesTimer) clearTimeout(sugestoesTimer);
      sugestoesTimer = setTimeout(function(){
        fetch("/api/emojis/publicos?q="+encodeURIComponent(termo),
              {credentials:"same-origin"})
          .then(function(r){return r.json()})
          .then(function(d){
            if(seq!==sugestoesSeq) return;
            var vistos = {}, juntos = [];
            doCatalogo.concat(d.itens||[]).forEach(function(x){
              var n = normNomeEmoji(x.nome);
              if(n && !vistos[n]){vistos[n]=true; juntos.push(x);}
              if(n && !PUBLICOS_POR_NOME[n] &&
                 (x.servidor||"").indexOf("emoji.gg")>=0)
                PUBLICOS_POR_NOME[n] = x;
            });
            mostrarSugestoes(campo, juntos);
          }).catch(function(){});
      }, 450);
    }
    ["f-emoji-status"].forEach(function(id){
      var campo = $(id); if(!campo) return;
      campo.addEventListener("input",function(){
        atualizarSugestoes(campo);
      });
      campo.addEventListener("blur",function(){
        setTimeout(function(){fecharSugestoes(campo)},250);
      });
    });
    document.addEventListener("click",function(e){
      var b = e.target.closest("button[data-sugestao]");
      if(!b) return;
      var campo = $(b.dataset.campo); if(!campo) return;
      var selSug = selecaoDoCampo(campo);
      var pos = selSug.fim;
      var antes = campo.value.slice(0,pos);
      var m = antes.match(/:([A-Za-z0-9_]{1,32})$/);
      var ini = m ? pos-m[0].length : pos;
      var inserido = ":"+b.dataset.sugestao+": ";
      substituirSelecao(campo, ini, pos, inserido,
        ini+inserido.length, ini+inserido.length);
      fecharSugestoes(campo);
    });
"""


def dashboard_page(cfg, msg="", erro="", aba="perfil", pos=0):
    p, f, m = cfg["perfil"], cfg["funcoes"], cfg["moderacao"]
    bv = cfg.get("bem_vindos") or {}
    notice = ""
    if msg:
        notice = f'<div class="msg ok">{esc(msg)}</div>'
    if erro:
        notice = f'<div class="msg err">{esc(erro)}</div>'

    status_opts = "".join(
        f'<option value="{v}"{" selected" if p.get("status") == v else ""}>{label}</option>'
        for v, label in STATUS_OPTIONS
    )

    idioma_clair = normalizar_idioma(cfg.get("idioma"))
    idioma_site = normalizar_idioma(cfg.get("idioma_site"))
    def _idioma_opts(atual, rotulo_pt):
        return (
            f'<option value="pt"{" selected" if atual == "pt" else ""}>{rotulo_pt}</option>'
            f'<option value="en"{" selected" if atual == "en" else ""}>English</option>')
    idiomas_html = f"""
        <div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🌐</span>Idiomas</h3></div>
        <label>Língua da Clair</label>
        <select name="idioma" id="f-idioma">{_idioma_opts(idioma_clair, "Português (língua materna)")}</select>
        <div class="hint">A língua que ela usa pra conversar com você no Discord. Português é a língua materna dela.</div>
        <label>Língua do site</label>
        <select name="idioma_site" id="f-idioma-site">{_idioma_opts(idioma_site, "Português")}</select>
        <div class="hint">Muda os textos deste site. Português é o padrão. Aperta Salvar pra guardar a escolha.</div>"""
    funcoes_html = "".join(
        f"""<div class="row"><span>{label}<small>{desc}</small></span>
        <label class="switch"><input type="checkbox" name="funcao_{key}"{" checked" if f.get(key) else ""}>
        <span class="slider"></span></label></div>"""
        for key, label, desc in FUNCOES
    )

    autorizados_txt = "\n".join(
        (a.get("id", "") + (" " + a.get("nome", "") if a.get("nome") else "")).strip()
        for a in cfg.get("autorizados", [])
    )
    palavras_txt = "\n".join(m.get("palavras_bloqueadas", []))
    mutes = m.get("mute_minutos", [2, 3, 4, 5])
    mutes_txt = ", ".join(str(x) for x in mutes)

    # ---- aba AutoMod: cada fiscalização com chavinha e ação ----
    am_cfg = cfg.get("automod") or {}
    def _am(chave):
        base = dict(DEFAULT_CONFIG["automod"].get(chave) or {})
        valor = am_cfg.get(chave)
        if isinstance(valor, dict):
            base.update(valor)
        return base
    def _am_num(valor, padrao, minimo, maximo):
        try:
            return max(minimo, min(maximo, int(round(float(valor)))))
        except (TypeError, ValueError):
            return padrao
    def _am_acao_opts(atual):
        atual = atual if atual in ("apagar", "avisar", "apagar_avisar") \
            else "apagar_avisar"
        return "".join(
            f'<option value="{v}"{" selected" if atual == v else ""}>{rotulo}</option>'
            for v, rotulo in (("apagar", "Apagar a mensagem"),
                              ("avisar", "Avisar a pessoa"),
                              ("apagar_avisar", "Apagar e avisar")))
    def _am_bloco(ico, titulo, desc, chave, campos_html=""):
        c = _am(chave)
        return f"""
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">{ico}</span>{titulo}</h3><div class="grupo-desc">{desc}</div></div>
        <div class="row"><span>{titulo}</span>
          <label class="switch"><input type="checkbox" name="am_{chave}_ligado"{" checked" if c.get("ligado") else ""}>
          <span class="slider"></span></label></div>
        {campos_html}
        <label>O que fazer quando pegar</label>
        <select name="am_{chave}_acao">{_am_acao_opts(c.get("acao"))}</select>"""
    am_palavras = _am("palavras")
    am_repetido = _am("repetido")
    am_links = _am("links")
    am_maiusculas = _am("maiusculas")
    am_excesso = _am("excesso")
    am_antispam = _am("antispam")
    am_escalada = _am("escalada")
    automod_html = (
        '<input type="hidden" name="am_presente" value="1">'
        + _am_bloco(
            "🚫", "Palavras proibidas do AutoMod",
            "Se alguém escrever uma dessas palavras no servidor, ela age na hora.",
            "palavras",
            f"""<label>Palavras bloqueadas (uma por linha)</label>
        <textarea name="am_palavras_lista">{esc(chr(10).join(str(x) for x in am_palavras.get("lista") or []))}</textarea>""")
        + _am_bloco(
            "🔁", "Texto repetido",
            "A mesma mensagem repetida várias vezes seguidas.",
            "repetido",
            f"""<label>Repetições pra pegar</label>
        <input type="text" name="am_repetido_vezes" inputmode="numeric" value="{_am_num(am_repetido.get("vezes"), 3, 2, 20)}">
        <label>Em quantos segundos</label>
        <input type="text" name="am_repetido_segundos" inputmode="numeric" value="{_am_num(am_repetido.get("segundos"), 60, 5, 3600)}">""")
        + _am_bloco(
            "✉️", "Convites de servidor",
            "Apaga convite de outro servidor do Discord (discord.gg/…).",
            "convites")
        + _am_bloco(
            "🔗", "Links externos",
            "Pega link de site na mensagem, menos os permitidos abaixo.",
            "links",
            f"""<label>Links permitidos (um por linha)</label>
        <textarea name="am_links_permitidos" placeholder="ex.: youtube.com">{esc(chr(10).join(str(x) for x in am_links.get("permitidos") or []))}</textarea>
        <div class="hint">Site que pode passar, mesmo com a regra ligada. Pode ser só o nome do site, tipo youtube.com.</div>""")
        + _am_bloco(
            "🔠", "Excesso de maiúsculas",
            "Mensagem gritando, quase tudo em letra maiúscula.",
            "maiusculas",
            f"""<label>Porcentagem de maiúsculas pra pegar</label>
        <input type="text" name="am_maiusculas_porcentagem" inputmode="numeric" value="{_am_num(am_maiusculas.get("porcentagem"), 70, 10, 100)}">
        <div class="hint">70 quer dizer: se 70% das letras forem maiúsculas, ela pega. Mensagem curtinha não conta.</div>""")
        + _am_bloco(
            "🎉", "Excesso de emojis, spoilers e menções",
            "Mensagem lotada de emoji, spoiler ou marcando gente demais.",
            "excesso",
            f"""<label>Máximo de emojis</label>
        <input type="text" name="am_excesso_emojis" inputmode="numeric" value="{_am_num(am_excesso.get("emojis"), 10, 1, 100)}">
        <label>Máximo de spoilers</label>
        <input type="text" name="am_excesso_spoilers" inputmode="numeric" value="{_am_num(am_excesso.get("spoilers"), 5, 1, 50)}">
        <label>Máximo de menções</label>
        <input type="text" name="am_excesso_mencoes" inputmode="numeric" value="{_am_num(am_excesso.get("mencoes"), 5, 1, 50)}">""")
        + _am_bloco(
            "🌀", "Texto zalgo",
            "Aquele texto todo deformado, cheio de risquinho em cima e embaixo das letras.",
            "zalgo")
        + _am_bloco(
            "🌊", "Anti-spam",
            "Muita mensagem em pouco tempo, da mesma pessoa.",
            "antispam",
            f"""<label>Mensagens pra pegar</label>
        <input type="text" name="am_antispam_mensagens" inputmode="numeric" value="{_am_num(am_antispam.get("mensagens"), 5, 2, 50)}">
        <label>Em quantos segundos</label>
        <input type="text" name="am_antispam_segundos" inputmode="numeric" value="{_am_num(am_antispam.get("segundos"), 5, 1, 600)}">""")
        + f"""
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">⚖️</span>Escalada dos avisos</h3><div class="grupo-desc">Cada aviso conta. Depois de tantos avisos, ela silencia ou bane. Zero desliga.</div></div>
        <label>Silenciar depois de quantos avisos (0 = desligado)</label>
        <input type="text" name="am_escalada_silenciar_apos" inputmode="numeric" value="{_am_num(am_escalada.get("silenciar_apos"), 0, 0, 50)}">
        <label>Silêncio de quantos minutos</label>
        <input type="text" name="am_escalada_silenciar_minutos" inputmode="numeric" value="{_am_num(am_escalada.get("silenciar_minutos"), 10, 1, 40320)}">
        <label>Banir depois de quantos avisos (0 = desligado)</label>
        <input type="text" name="am_escalada_banir_apos" inputmode="numeric" value="{_am_num(am_escalada.get("banir_apos"), 0, 0, 50)}">
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🕊️</span>Exceções</h3><div class="grupo-desc">Onde e quem o AutoMod não fiscaliza. Você sempre fica de fora do castigo.</div></div>
        <label>Canais isentos (um por linha: nome ou ID)</label>
        <textarea name="am_canais_isentos" placeholder="ex.: comandos-bot">{esc(chr(10).join(str(x) for x in am_cfg.get("canais_isentos") or []))}</textarea>
        <label>Cargos isentos (um por linha: nome ou ID)</label>
        <textarea name="am_cargos_isentos" placeholder="ex.: Moderador">{esc(chr(10).join(str(x) for x in am_cfg.get("cargos_isentos") or []))}</textarea>
        <div class="hint">Quem tiver um desses cargos pode escrever sem o AutoMod pegar.</div>"""
    )

    _v = esc(cfg.get("atualizado_em") or "0")
    # Prévia = perfil real atual no Discord (publicado pela Clair a
    # cada minuto), não o upload antigo salvo na config. Sem banner
    # no Discord, prévia sem banner. Upload novo escolhido no editor
    # troca a prévia na hora (JS), sem mexer nisto.
    perfil_atual = load_perfil_atual()
    foto_src = perfil_atual.get("foto_url") or ""
    banner_src = perfil_atual.get("banner_url") or ""
    cartao_src = f"/img/cartao?v={_v}" if bv.get("cartao_fundo_base64") else ""
    bv_estilo = bv.get("estilo") if bv.get("estilo") in ("embed", "imagem", "ambos") else "embed"
    bv_cor_texto = bv.get("cartao_cor_texto") or "#ffffff"
    if not (isinstance(bv_cor_texto, str) and len(bv_cor_texto) == 7 and bv_cor_texto.startswith("#")):
        bv_cor_texto = "#ffffff"
    # Ajustes do cartão (tamanho, foto e borda), com padrões de sempre.
    def _bv_opcao(valor, opcoes, padrao):
        return valor if valor in opcoes else padrao
    def _bv_numero(valor, padrao, minimo, maximo):
        try:
            return max(minimo, min(maximo, int(round(float(valor)))))
        except (TypeError, ValueError):
            return padrao
    bv_cartao_tamanho = _bv_opcao(
        bv.get("cartao_tamanho"),
        ("padrao", "grande", "quadrado", "alto"), "padrao")
    bv_foto_posicao = _bv_opcao(
        bv.get("cartao_foto_posicao"),
        ("esquerda", "centro", "direita"), "esquerda")
    bv_foto_formato = _bv_opcao(
        bv.get("cartao_foto_formato"),
        ("circulo", "quadrado", "arredondado"), "circulo")
    bv_foto_tamanho = _bv_numero(bv.get("cartao_foto_tamanho"), 60, 30, 90)
    bv_borda_ligada = bv.get("cartao_borda_ligada")
    bv_borda_ligada = True if bv_borda_ligada is None else bool(bv_borda_ligada)
    bv_borda_cor = bv.get("cartao_borda_cor") or "#e11d2e"
    if not (isinstance(bv_borda_cor, str) and len(bv_borda_cor) == 7
            and bv_borda_cor.startswith("#")):
        bv_borda_cor = "#e11d2e"
    bv_borda_grossura = _bv_numero(bv.get("cartao_borda_grossura"), 8, 0, 24)
    def _bv_select_opts(atual, opcoes):
        return "".join(
            f'<option value="{v}"{" selected" if atual == v else ""}>{rotulo}</option>'
            for v, rotulo in opcoes)
    bv_tamanho_opts = _bv_select_opts(bv_cartao_tamanho, (
        ("padrao", "Largo — 1000×500 (o de sempre)"),
        ("grande", "Grande — 1200×600"),
        ("quadrado", "Quadrado — 900×900"),
        ("alto", "Alto — 800×1000"),
    ))
    bv_posicao_opts = _bv_select_opts(bv_foto_posicao, (
        ("esquerda", "⬅️ Esquerda"),
        ("centro", "⏺️ Centro (foto em cima, textos embaixo)"),
        ("direita", "➡️ Direita"),
    ))
    bv_formato_opts = _bv_select_opts(bv_foto_formato, (
        ("circulo", "⭕ Círculo (redonda)"),
        ("arredondado", "🔲 Quadrado arredondado"),
        ("quadrado", "⬛ Quadrado"),
    ))
    var_chips = [
        ("＋ Quem entrou", "{membro}"),
        ("＋ Quem convidou", "{convidado_por}"),
        ("＋ Convites", "{convites}"),
        ("＋ Hora", "{hora}"),
        ("＋ Servidor", "{servidor}"),
        ("＋ Membros", "{quantidade}"),
    ]
    def chips(alvo):
        botoes = "".join(
            f'<button type="button" class="varchip" data-target="{alvo}" data-var="{esc(var)}">{esc(rotulo)}</button>'
            for rotulo, var in var_chips
        )
        return f'<div class="varchips" title="Toque para colocar na mensagem">{botoes}</div>'
    def editor_barra(alvo, atividade=False):
        # Bio: markdown do Discord. Atividade/status: markdown NÃO
        # renderiza lá, então B/I/código viram fonte Unicode e
        # spoiler/citação/título ficam desligados (só bio).
        botoes = [
            ("negrito", "<b>B</b>", "Negrito"),
            ("italico", "<i>I</i>", "Itálico"),
            ("sublinhado", "<u>U</u>", "Sublinhado"),
            ("riscado", "<s>S</s>", "Riscado"),
            ("codigo", "&lt;/&gt;", "Código"),
            ("spoiler", "👁️", "Spoiler (só bio)"),
            ("citacao", "❝", "Citação (só bio)"),
            ("titulo", "Título", "Título (só bio)"),
            ("subtexto", "pequeno", "Texto pequeno (só bio)"),
        ]
        html_botoes = "".join(
            f'<button type="button" data-editor="{alvo}" data-formato="{fmt}" '
            f'title="{titulo}"'
            + (' disabled' if atividade and fmt in
               ("spoiler", "citacao", "titulo", "subtexto") else "")
            + f'>{rotulo}</button>'
            for fmt, rotulo, titulo in botoes)
        fontes = [
            ("cursivo", "𝒞𝓁𝒶𝒾𝓇 cursivo"),
            ("gotico", "𝔈𝔩𝔞𝔦𝔯 gótico"),
            ("negrito", "𝐂𝐥𝐚𝐢𝐫 negrito"),
            ("italico", "𝐶𝑙𝑎𝑖𝑟 itálico"),
            ("mono", "𝙲𝚕𝚊𝚒𝚛 mono"),
            ("pequeno", "ᴄʟᴀɪʀ pequeno"),
        ]
        opcoes = "".join(
            f'<option value="{v}">{rotulo}</option>' for v, rotulo in fontes)
        return (
            f'<div class="editor-barra" data-barra="{alvo}">{html_botoes}'
            f'<select data-fonte-select="{alvo}" aria-label="Fonte estilizada">'
            f'{opcoes}</select>'
            f'<button type="button" data-fonte-aplicar="{alvo}">Aplicar fonte</button>'
            f'</div>')
    toast = (f'<div class="toast" id="toast">✓ {esc(msg)}</div>' if msg else '<div class="toast" id="toast" style="display:none"></div>')
    emojis_cfg = cfg.get("emojis") or {}
    emojis_canal = emojis_cfg.get("canal") or "comandos-bot"
    emojis_estado = load_emojis_state()
    emojis_json = json.dumps(emojis_estado, ensure_ascii=False).replace("</", "<\\/")
    teste_cfg = bv.get("teste") or {}
    teste_canal = teste_cfg.get("canal") or bv.get("canal", "")
    abas_validas = ("perfil", "funcoes", "comandos", "bemvindos",
                    "autorizados", "moderacao",
                    "automod", "servidores") + (("emojis",) if MOSTRAR_EMOJIS_UI else ())
    if aba not in abas_validas:
        aba = "bemvindos" if msg.startswith("Teste pedido") else "perfil"
    try:
        pos = max(0, min(100000, int(pos)))
    except (TypeError, ValueError):
        pos = 0
    def cls_btn(nome):
        return ' class="ativa"' if aba == nome else ""
    def cls_sec(nome):
        return "card visivel" if aba == nome else "card"
    # Aba Emojis escondida por enquanto (MOSTRAR_EMOJIS_UI); o
    # seletor de emoji do status abaixo fica sempre visível.
    btn_emojis_html = (
        f'<button type="button" data-aba="emojis"{cls_btn("emojis")}>'
        '😈 Emojis</button>' if MOSTRAR_EMOJIS_UI else "")
    # Aba Comandos (pedido de 2026-12-30): organizar o que ela já sabe
    # fazer em utilitários e administrativos. Só entra comando que
    # existe de verdade no main.py dela; sem liga/desliga inventado.
    # Cada item: (nomes, descrição PT, descrição EN, exemplo, selo PT/EN)
    _cmd_utilitarios = [
        (("!ajuda",), "Mostra a lista de comandos dela no Discord.",
         "Shows her command list on Discord.", "!ajuda", None),
        (("/nick", "!nick"),
         "Pesquisa o perfil público de uma pessoa: foto, cargos, badges, Spotify/atividade e nicks anteriores que ela anotou.",
         "Looks up someone's public profile: photo, roles, badges, Spotify/activity and previous nicknames she recorded.",
         "!nick @pessoa", None),
        (("/select", "!select"),
         "Qualquer pessoa escolhe 1 cor pro nome, só uma por vez: escolher outra tira a anterior sozinha. Membro comum só pega a própria cor; administrador pode trocar a cor de um membro ou bot, escolhendo a pessoa no comando. Tem preto, branco e cor aleatória. Sem cor criada, o dono roda /cores primeiro.",
         "Anyone picks 1 color for their name, only one at a time: picking another removes the previous one automatically. Regular members only pick their own color; admins can change a member's or bot's color by picking the person in the command. Includes black, white and a random color option. With no colors created, the owner runs /cores first.",
         "!select rosa neon · admin: !select @pessoa rosa neon", None),
        (("!ping",), "Confere se ela está online.",
         "Checks if she is online.", "!ping", None),
        (("!servidor",), "Mostra membros, canais, cargos e dono do servidor.",
         "Shows the server's members, channels, roles and owner.",
         "!servidor", None),
        (("!canais",), "Lista os canais de texto do servidor.",
         "Lists the server's text channels.", "!canais", None),
        (("!cargos",), "Lista os cargos do servidor, de cima pra baixo.",
         "Lists the server roles, top to bottom.", "!cargos", None),
        (("!uso",), "Mostra quanto da IA gratuita ela já usou desde que ligou.",
         "Shows how much of the free AI she has used since turning on.",
         "!uso", None),
        (("!memoria",), "Mostra o que ela guardou na memória permanente.",
         "Shows what she saved in her permanent memory.", "!memoria",
         ("só dono", "owner only")),
        (("!dado",), "Rola um dado de 1 a 6.",
         "Rolls a die from 1 to 6.", "!dado", None),
        (("!moeda",), "Joga cara ou coroa.",
         "Flips heads or tails.", "!moeda", None),
        (("!tabuada",), "Mostra a tabuada reduzida de um número de 2 a 9.",
         "Shows the reduced times table for a number from 2 to 9.",
         "!tabuada 7", None),
        (("!imagem",), "Gera uma imagem a partir da descrição.",
         "Generates an image from a description.",
         "!imagem um gato astronauta na lua", None),
        (("!voce",), "Busca uma imagem na internet.",
         "Searches for an image on the internet.", "!voce gato preto", None),
        (("!avatar",), "Mostra a foto de perfil de alguém em tamanho grande.",
         "Shows someone's profile photo in large size.",
         "!avatar @pessoa", None),
        (("!iconedoservidor",), "Mostra o ícone do servidor em tamanho grande.",
         "Shows the server icon in large size.", "!iconedoservidor", None),
        (("!limpardm",),
         "Apaga as mensagens dela no seu privado com ela.",
         "Deletes her messages in your DM with her.", "!limpardm", None),
    ]
    _cmd_administrativos = [
        (("/autopurge", "!autopurge"),
         "Apaga as mensagens do canal das últimas X tempo que você botar: 30s, 5m minutos, 1h, 2d dias, 1w semana; pode somar, tipo 1d2h ou 1m5s. As fixadas são sempre ignoradas.",
         "Deletes the channel messages from the last X time you set: 30s, 5m minutes, 1h, 2d days, 1w week; parts add up, like 1d2h or 1m5s. Pinned messages are always ignored.",
         "!autopurge 1h · /autopurge tempo:2d", ("só dono", "owner only")),
        (("/purge", "!purge"),
         "Apaga uma quantidade de mensagens mais recentes do canal, uma única vez. As fixadas são ignoradas. Limite de 2000 por execução, alcançando até as mensagens mais antigas.",
         "Deletes a number of the channel's most recent messages, in one go. Pinned messages are ignored. Limit of 2000 per run, reaching even the oldest messages.",
         "!purge 10 · /purge quantidade:10", ("só admin", "admin only")),
        (("/cargo adicionar", "/cargo remover", "!cargo"),
         "Dá ou tira um cargo pelo nome. Só administrador do servidor usa, inclusive no próprio cargo.",
         "Gives or removes a role by name. Server admins only, including on your own roles.",
         "!cargo adicionar mulher", ("só admin", "admin only")),
        (("/cores", "!cores"),
         "Cria em massa os cargos só de cor pro perfil, em degradê, sem permissão nenhuma — e deixa eles acima dos outros cargos, porque cargo de cor precisa ficar acima pra cor aparecer no nome.",
         "Creates all the color-only profile roles at once, in gradients, with no permissions — placed above the other roles, because a color role must sit above the rest for the color to show on the name.",
         "!cores", ("só dono", "owner only")),
        (("/nukecores", "!nukecores", "nukecores"),
         "Apaga todos os cargos de cor que ela criou, só esses.",
         "Deletes every color role she created, only those.",
         "nukecores", ("só dono", "owner only")),
        (("!criarcanal", "!apagarcanal"),
         "Cria ou apaga um canal de texto ou de voz.",
         "Creates or deletes a text or voice channel.",
         "!criarcanal texto laboratorio", ("só dono", "owner only")),
        (("!criarcargo", "!movercargo"),
         "Cria um cargo novo ou move um cargo pra cima ou pra baixo.",
         "Creates a new role or moves a role up or down.",
         "!criarcargo Nome do Cargo", ("só dono", "owner only")),
        (("!limpar",), "Apaga uma quantidade de mensagens do canal.",
         "Deletes a number of messages from the channel.",
         "!limpar 10", ("só dono", "owner only")),
        (("!ia on", "!ia off"), "Liga ou desliga o modo IA de conversa dela.",
         "Turns her AI chat mode on or off.", "!ia off",
         ("só dono", "owner only")),
        (("!voz",), "Liga ou desliga ela responder com áudio.",
         "Turns her audio replies on or off.", "!voz off",
         ("só dono", "owner only")),
        (("!entrar", "!sair", "!falar"),
         "Entra na sua call, sai da call ou fala um texto na call.",
         "Joins your call, leaves the call or speaks a text in the call.",
         "!entrar", ("só dono", "owner only")),
        (("!permitir", "!tirarpermissao", "!permitidos"),
         "Decide quem mais pode falar com ela e mostra quem está autorizado.",
         "Decides who else can talk to her and shows who is allowed.",
         "!permitir @pessoa", ("só dono", "owner only")),
        (("conversando com ela",),
         "Administração por conversa: pede falando normal que ela cria/apaga canal e cargo, bane, silencia, mexe em convite, emoji, webhook e mais.",
         "Administration by chat: just ask normally and she creates/deletes channels and roles, bans, mutes, handles invites, emojis, webhooks and more.",
         "cria um canal chamado laboratorio", ("só dono", "owner only")),
    ]
    def _cmd_lista_html(itens):
        partes = []
        for nomes, desc_pt, desc_en, exemplo, selo in itens:
            desc = desc_en if idioma_site == "en" else desc_pt
            selo_txt = ""
            if selo:
                selo_txt = ('<span class="cmd-selo">'
                            + esc(selo[1] if idioma_site == "en" else selo[0])
                            + "</span>")
            nomes_html = "".join(f"<code>{esc(n)}</code>" for n in nomes)
            busca = " ".join(nomes) + " " + desc_pt + " " + desc_en
            partes.append(
                f'<div class="cmd-item" data-busca="{esc(busca.lower())}">'
                f'<div class="cmd-nomes">{nomes_html}{selo_txt}</div>'
                f'<div class="cmd-desc">{esc(desc)}</div>'
                f'<div class="cmd-ex">{"Example" if idioma_site == "en" else "Exemplo"}: '
                f"<code>{esc(exemplo)}</code></div></div>")
        return "".join(partes)
    _cmd_txt = {
        "desc": ("Everything she already knows how to do, organized. "
                 "Slash answers only you can see; ! answers in the channel."
                 if idioma_site == "en" else
                 "Tudo que ela já sabe fazer, organizado. Resposta de "
                 "slash só você vê; resposta de ! aparece no canal."),
        "busca": ("Search a command…" if idioma_site == "en"
                  else "Buscar um comando…"),
        "util": "Utilities" if idioma_site == "en" else "Utilitários",
        "util_desc": ("Lookups and everyday use."
                      if idioma_site == "en" else
                      "Consulta e uso do dia a dia."),
        "admin": ("Administrative" if idioma_site == "en"
                  else "Administrativos"),
        "admin_desc": ("Commands that change the server. Owner only, "
                       "except where noted."
                       if idioma_site == "en" else
                       "Comandos que mexem no servidor. Só o dono usa, "
                       "salvo onde estiver marcado."),
        "vazio": ("No command found with that name."
                  if idioma_site == "en" else
                  "Nenhum comando achado com esse nome."),
        "cores_titulo": ("🎨 Color roles go on top"
                         if idioma_site == "en" else
                         "🎨 Cargo de cor fica acima"),
        "cores_desc": ("A color role must sit above the other roles "
                       "for the color to show on the name, even with "
                       "no permissions at all. No organizing command: "
                       "when someone picks a color with /select, the "
                       "color roles reorganize themselves on top."
                       if idioma_site == "en" else
                       "Cargo de cor precisa ficar acima dos outros "
                       "cargos pra cor aparecer no nome, mesmo sem "
                       "permissão nenhuma. Sem comando de organizar: "
                       "ao escolher uma cor no /select, os cargos de "
                       "cor se organizam acima sozinhos."),
    }
    comandos_html = f"""
        <p class="aba-desc">{_cmd_txt['desc']}</p>
        <input type="text" class="cmd-busca" id="cmd-busca" enterkeyhint="search" autocomplete="off" placeholder="🔎 {_cmd_txt['busca']}">
        <div class="grupo" data-cmd-grupo><h3 class="grupo-titulo"><span class="g-ico">🧰</span>{_cmd_txt['util']}</h3><div class="grupo-desc">{_cmd_txt['util_desc']}</div>
        <div class="cmd-lista">{_cmd_lista_html(_cmd_utilitarios)}</div></div>
        <div class="grupo" data-cmd-grupo><h3 class="grupo-titulo"><span class="g-ico">🛠️</span>{_cmd_txt['admin']}</h3><div class="grupo-desc">{_cmd_txt['admin_desc']}</div>
        <div class="cmd-lista">{_cmd_lista_html(_cmd_administrativos)}</div></div>
        <div class="cmd-vazio" id="cmd-vazio">{_cmd_txt['vazio']}</div>
        <div class="cmd-cores-box">
          <div class="cmd-nomes"><code>{_cmd_txt['cores_titulo']}</code></div>
          <div class="cmd-desc">{_cmd_txt['cores_desc']}</div>
        </div>"""
    # Seletor de emoji do status (pedido de 2026-12-30): tabelinha
    # estilo Discord, emoji do lado do texto, busca na internet.
    emoji_status_html = f"""
        <input type="hidden" name="emoji_status" id="f-emoji-status" value="{esc(p.get('emoji_status',''))}">
        <button type="button" class="dc-emoji-btn" id="emoji-status-abrir"
          aria-expanded="false" aria-label="Emoji do status" title="Emoji do status">
          <span id="emoji-status-atual-emoji">🙂</span>
        </button>"""
    emoji_painel_html = """
        <div class="emoji-status-painel" id="emoji-status-painel" style="display:none">
          <input type="text" class="es-busca" id="emoji-status-busca" enterkeyhint="search" autocomplete="off" placeholder="🔎 Buscar emoji">
          <div class="hint" id="emoji-status-busca-status"></div>
          <div id="emoji-status-secoes"></div>
        </div>"""
    _presencas = [
        ("online", "#23a55a", "Online"), ("idle", "#f0b232", "Ausente"),
        ("dnd", "#f23f43", "Não perturbe"),
        ("invisible", "#80848e", "Invisível"),
        ("streaming", "#9146ff", "Transmitindo"),
    ]
    presenca_html = "".join(
        f'<button type="button" data-status="{v}"'
        f'{" class=\"ativo\"" if p.get("status") == v else ""}>'
        f'<span class="dc-dot" style="background:{cor}"></span>{rotulo}</button>'
        for v, cor, rotulo in _presencas)
    if MOSTRAR_EMOJIS_UI:
        aba_emojis_html = f"""
      <section class="{cls_sec('emojis')}" id="aba-emojis"><h2>Emojis e figurinhas</h2>
        <div class="hint">Tudo que a Clair pode mandar: emojis e figurinhas dos servidores onde ela está, inclusive animados. Em cada emoji dá pra mandar no canal, usar no status dela ou colocar na bio, sem copiar código.</div>
        <label>Canal pra onde ela manda (nome ou ID)</label>
        <input type="text" name="emoji_canal" id="f-emoji-canal" value="{esc(emojis_canal)}" placeholder="ex.: comandos-bot">
        <label>Buscar nos emojis dela</label>
        <input type="text" id="emoji-busca" enterkeyhint="search" autocomplete="off" placeholder="digita e já aparece — ex.: cat, pepe">
        <div class="hint">O resultado aparece enquanto você digita, sem apertar nada. Se não achar, tenta em inglês: cat, pepe, heart.</div>
        <button class="btn teste" type="button" id="emoji-atualizar">🔄 Atualizar lista</button>
        <div class="hint" id="emoji-status"></div>
        <div class="prev-label">Emojis</div>
        <div class="emoji-grid" id="emoji-grade"></div>
        <div class="prev-label">Figurinhas</div>
        <div class="emoji-grid fig-grid" id="figurinha-grade"></div>
        <div class="prev-label">🌐 Emojis públicos (emoji.gg)</div>
        <div class="hint">Emojis de fora, sem ela estar no servidor dono: ela importa o escolhido como emoji dela mesma e manda no canal, usa no status ou coloca na bio, inclusive animado.</div>
        <label>Buscar emoji público</label>
        <input type="text" id="emoji-publico-busca" enterkeyhint="search" autocomplete="off" placeholder="ex.: cat, pepe, anime, heart">
        <button class="btn teste" type="button" id="emoji-publico-btn">🔎 Buscar</button>
        <div class="hint">O resultado aparece enquanto você digita, ou toca em Buscar. Em inglês acha mais: cat, pepe, anime.</div>
        <div class="hint" id="emoji-publico-status"></div>
        <div class="emoji-grid" id="emoji-publico-grade"></div>
        <label>Colar código de emoji</label>
        <input type="text" id="emoji-codigo-manual" placeholder="ex.: &lt;a:nome:123456789012345678&gt;">
        <button class="btn teste" type="button" id="emoji-codigo-btn">📨 Mandar esse código no canal</button>
        <div class="hint">Viu um emoji em outro servidor? Cola o código dele aqui que ela manda pelo código mesmo.</div>
      </section>"""
    else:
        aba_emojis_html = ""
    # Aba Servidores (pedido de 2027-01-01): só mostrar onde ela está.
    _srv = load_servidores()
    _srv_itens = []
    for _g in _srv["servidores"]:
        _icone = (f'<img class="srv-icone" src="{esc(_g["icone_url"])}" alt="">'
                  if _g["icone_url"] else '<div class="srv-icone">🏰</div>')
        _dono = f' · dono: {esc(_g["dono"])}' if _g["dono"] else ""
        _srv_itens.append(
            f'<div class="srv-item">{_icone}<div>'
            f'<div class="srv-nome">{esc(_g["nome"])}</div>'
            f'<div class="srv-meta">👥 {_g["membros"]} membros{_dono}<br>'
            f'ID: {esc(_g["id"])}</div></div></div>')
    _srv_quando = ""
    if _srv["atualizado_em"]:
        try:
            import datetime as _dt_srv
            _q = _dt_srv.datetime.fromisoformat(_srv["atualizado_em"])
            _q = _q.astimezone(_dt_srv.timezone(
                _dt_srv.timedelta(hours=-3)))
            _srv_quando = _q.strftime("%d/%m/%Y às %H:%M")
        except ValueError:
            _srv_quando = ""
    _srv_rodape = (f"Atualizado em {_srv_quando}. Ela confere de novo "
                   "a cada minuto." if _srv_quando else
                   "Ela ainda não mandou a lista. Espera um minutinho "
                   "e recarrega a página.")
    aba_servidores_html = f"""
      <section class="{cls_sec('servidores')}" id="aba-servidores"><h2><span class="h2-ico">🏰</span>Servidores</h2>
        <p class="aba-desc">Os servidores do Discord onde ela está agora.</p>
        <div class="srv-lista" id="srv-lista">{''.join(_srv_itens) if _srv_itens else '<div class="srv-vazio">Nenhum servidor na lista ainda.</div>'}</div>
        <div class="hint" id="srv-quando">{esc(_srv_rodape)}</div>
      </section>"""
    body = f"""
    <header class="masthead"><div class="monograma"><span>C</span></div>
    <div class="masthead-txt"><h1>Clair<span class="ponto">.</span></h1>
    <div class="sub">configuração dela, do seu jeito</div></div></header>
    {notice}{toast}
    <form method="post" action="/salvar" enctype="multipart/form-data" id="form">
      <div class="msg ok" id="rascunho-aviso" style="display:none">📝 Rascunho restaurado — continua de onde você parou. Aperta Salvar pra valer.</div>
      <input type="hidden" name="aba_atual" id="f-aba" value="{aba}">
      <input type="hidden" name="posicao" id="f-pos" value="{pos}">
      <nav class="tabs" id="tabs">
        <button type="button" data-aba="perfil"{cls_btn("perfil")}>👤 Perfil</button>
        <button type="button" data-aba="funcoes"{cls_btn("funcoes")}>⚙️ Funções</button>
        <button type="button" data-aba="comandos"{cls_btn("comandos")}>⌨️ Comandos</button>
        <button type="button" data-aba="bemvindos"{cls_btn("bemvindos")}>👋 Bem-vindos</button>
        <button type="button" data-aba="autorizados"{cls_btn("autorizados")}>💬 Quem pode falar</button>
        <button type="button" data-aba="moderacao"{cls_btn("moderacao")}>🛡️ Moderação</button>
        <button type="button" data-aba="automod"{cls_btn("automod")}>🤖 AutoMod</button>
        <button type="button" data-aba="servidores"{cls_btn("servidores")}>🏰 Servidores</button>
        {btn_emojis_html}
      </nav>

      <section class="{cls_sec('perfil')}" id="aba-perfil"><h2><span class="h2-ico">👤</span>Perfil</h2>
        <p class="aba-desc">Como ela aparece no Discord: nome, foto, banner, bio e status.</p>
        <div class="prev-label">Prévia — como fica no Discord</div>
        <div class="pcard">
          <div class="pbanner" id="pv-banner"></div>
          <div class="pbody">
            <div class="pava-wrap"><div class="pava" id="pv-foto">🖤</div><div class="pdot" id="pv-dot"></div></div>
            <div class="pname" id="pv-nome"></div>
            <div class="pusername" id="pv-username"></div>
            <div class="pact" id="pv-atividade"></div>
            <div class="pbio" id="pv-bio"></div>
          </div>
        </div>
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🏷️</span>Nome</h3><div class="grupo-desc">O nome que aparece pra todo mundo.</div></div>
        <label>Nome no servidor (display name)</label>
        <input type="text" name="nome_exibicao" id="f-nome-exibicao" maxlength="32" value="{esc(p.get('nome_exibicao',''))}" placeholder="ex.: Clair 🖤">
        <div class="hint">É o apelido dela dentro do servidor My World Maiden — o nome grande que aparece lá. Bot não tem display name global no Discord, então esse nome vale só dentro do servidor. Deixa vazio pra tirar o apelido e mostrar só o nome de usuário abaixo.</div>
        <label>Nome de usuário (name tag)</label>
        <input type="text" name="nome" id="f-nome" maxlength="32" value="{esc(p.get('nome',''))}">
        <div class="hint">O nome único dela no Discord. O Discord limita trocas seguidas: se travar, ela espera 1 hora e tenta de novo sozinha. O número antigo no final (tipo #1525) é do Discord e não dá pra tirar — bot mantém esse número.</div>
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🖼️</span>Foto e banner</h3><div class="grupo-desc">Escolhe a imagem, arrasta e dá zoom pra encaixar.</div></div>
        <label>Foto de perfil</label>
        <input type="file" name="foto" id="f-foto" accept="image/*">
        <div class="hint">Escolhe a imagem e arrasta pra posicionar no círculo, com zoom no slider ou na pinça. Só o recorte final é enviado, bem leve. Deixe vazio para manter a foto atual.</div>
        <div class="recorte" id="editor-foto" style="display:none">
          <div class="recorte-palco foto" id="palco-foto"><img id="recorte-img-foto" alt=""><div class="recorte-mascara circulo"></div></div>
          <label>Zoom da foto</label>
          <input type="range" id="zoom-foto" min="1" max="3" step="0.01" value="1">
          <div class="hint">Arrasta a imagem com o dedo pra encaixar no círculo.</div>
        </div>
        <label>Banner</label>
        <input type="file" name="banner" id="f-banner" accept="image/*">
        <div class="hint">Mesma coisa: arrasta e dá zoom pra encaixar no retângulo largo. Deixe vazio para manter o banner atual.</div>
        <div class="recorte" id="editor-banner" style="display:none">
          <div class="recorte-palco banner" id="palco-banner"><img id="recorte-img-banner" alt=""><div class="recorte-mascara"></div></div>
          <label>Zoom do banner</label>
          <input type="range" id="zoom-banner" min="1" max="3" step="0.01" value="1">
          <div class="hint">Arrasta a imagem com o dedo pra encaixar no retângulo.</div>
        </div>
<div class="dc-card">
        <label>Sobre mim</label>
        {editor_barra("f-bio")}
        <div class="editor-visual" id="editor-f-bio" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Bio" data-campo="f-bio" data-placeholder="Escreve aqui… digita :pepe: que o emoji aparece inteiro aqui dentro">{esc(p.get('bio',''))}</div>
        <input type="hidden" name="bio" id="f-bio" value="{esc(p.get('bio',''))}">
        <div class="emoji-sugestoes" id="sugestoes-f-bio"></div>
        <div class="contador" id="contador-bio"></div>
        <label>Status</label>
        <select name="status" id="f-status" style="display:none">{status_opts}</select>
        <div class="dc-presenca" id="dc-presenca">{presenca_html}</div>
        <div id="stream-campos" style="display:none">
          <label>Link da Twitch</label>
          <input type="text" name="stream_url" id="f-stream-url" maxlength="200" value="{esc(p.get('stream_url',''))}" placeholder="https://twitch.tv/seucanal">
          <label>Texto da transmissão</label>
          <input type="text" name="stream_texto" id="f-stream-texto" maxlength="128" value="{esc(p.get('stream_texto',''))}" placeholder="ex.: ao vivo com a Clair 🖤">
        </div>
        <label>Frase do status</label>
        <div class="dc-frase">
          {emoji_status_html}
          <div class="editor-visual" id="editor-f-atividade" contenteditable="true" role="textbox" aria-multiline="false" aria-label="Texto de atividade" data-campo="f-atividade" data-placeholder="ex.: filha de sxsmi">{esc(p.get('atividade',''))}</div>
          <input type="hidden" name="atividade" id="f-atividade" value="{esc(p.get('atividade',''))}">
          <button type="button" class="dc-tirar" id="emoji-status-tirar" aria-label="Tirar emoji" title="Tirar emoji">✕</button>
        </div>
        {emoji_painel_html}
        <div class="emoji-sugestoes" id="sugestoes-f-atividade"></div>
        {editor_barra("f-atividade", atividade=True)}
        <div class="contador" id="contador-atividade"></div>
      </div>
      </section>

      <section class="{cls_sec('funcoes')}" id="aba-funcoes"><h2><span class="h2-ico">⚙️</span>Funções</h2>
        <p class="aba-desc">Liga e desliga o que ela faz. Chavinha acesa em dourado = ligado.</p>
        {idiomas_html}
        {funcoes_html}</section>

      <section class="{cls_sec('comandos')}" id="aba-comandos"><h2><span class="h2-ico">⌨️</span>Comandos</h2>
        {comandos_html}
      </section>

      <section class="{cls_sec('autorizados')}" id="aba-autorizados"><h2><span class="h2-ico">💬</span>Quem pode falar com ela</h2>
        <p class="aba-desc">Além de você, quem ela escuta — e a palavra secreta pra ela te reconhecer.</p>
        <input type="hidden" name="responder_outros_presente" value="1">
        <div class="row"><span>Responder outras pessoas<small>Ela conversa com quem falar com ela. Você, o dono, ela sempre responde, sem chavinha. Desligado, só você e os autorizados. Administração e suas coisas continuam só suas.</small></span>
          <label class="switch"><input type="checkbox" name="funcao_responder_outros"{" checked" if f.get("responder_outros", True) else ""}>
          <span class="slider"></span></label></div>
        <div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">👥</span>Pessoas autorizadas</h3></div>
        <label>Uma pessoa por linha: ID do Discord e, se quiser, o nome</label>
        <textarea name="autorizados" placeholder="123456789012345678 Maria">{esc(autorizados_txt)}</textarea>
        <div class="hint">Você, Gabriel, sempre pode. Aqui vão só as outras pessoas. O ID você pega tocando no perfil da pessoa com o Modo Desenvolvedor ligado.</div>
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🔑</span>Palavra secreta do dono</h3><div class="grupo-desc">Só funciona no privado dela.</div></div>
        <label>Palavra secreta do dono (só no privado dela)</label>
        <input type="password" name="palavra_dono" id="f-palavra-dono" autocomplete="off" maxlength="100" placeholder="{"Já tem palavra definida — digita só pra trocar" if cfg.get("palavra_dono_hash") else "Nenhuma palavra definida"}">
        <div class="hint">{"✅ Já existe uma palavra definida. Deixa vazio pra manter a mesma." if cfg.get("palavra_dono_hash") else "Nenhuma palavra definida ainda."} Quem mandar essa palavra no privado dela é reconhecido como você por 1 hora, e ela te avisa na conta principal. A palavra não fica guardada aqui, só uma impressão dela.</div>
        <div class="row"><span>Apagar a palavra secreta<small>Desliga esse reconhecimento</small></span>
          <label class="switch"><input type="checkbox" name="palavra_dono_apagar">
          <span class="slider"></span></label></div>
      </section>

      <section class="{cls_sec('moderacao')}" id="aba-moderacao"><h2><span class="h2-ico">🛡️</span>Moderação</h2>
        <p class="aba-desc">O que ela faz quando alguém escreve palavra proibida no servidor.</p>
        <div class="row"><span>Moderação<small>Apaga xingamento e castiga quem passar do limite</small></span>
          <label class="switch"><input type="checkbox" name="funcao_moderacao"{" checked" if f.get("moderacao", True) else ""}>
          <span class="slider"></span></label></div>
        <div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🚫</span>Palavras proibidas</h3></div>
        <label>Palavras bloqueadas (uma por linha)</label>
        <textarea name="palavras">{esc(palavras_txt)}</textarea>
        <div class="hint">Se alguém escrever uma dessas, ela age na hora. Você nunca é castigado.</div>
        <div class="row"><span>Apagar a mensagem<small>Some na hora do canal</small></span>
          <label class="switch"><input type="checkbox" name="mod_apagar"{" checked" if m.get('apagar_mensagem') else ""}>
          <span class="slider"></span></label></div>
        <div class="row"><span>Te avisar no privado<small>Quem foi, onde e quantas vezes</small></span>
          <label class="switch"><input type="checkbox" name="mod_avisar"{" checked" if m.get('avisar_gabriel') else ""}>
          <span class="slider"></span></label></div>
<div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">🔇</span>Castigos</h3><div class="grupo-desc">Silêncio que aumenta a cada vez, até o banimento.</div></div>
        <label>Castigo de silêncio, em minutos (1ª, 2ª, 3ª, 4ª vez)</label>
        <input type="text" name="mutes" value="{esc(mutes_txt)}">
        <div class="hint">Exemplo: 2, 3, 4, 5 — cada vez que a pessoa repete, o silêncio aumenta.</div>
        <label>Banir na vez número</label>
        <input type="text" name="banir_na_vez" inputmode="numeric" value="{esc(m.get('banir_na_vez',5))}">
        <div class="hint">Na vez que você escolher, ela bane a pessoa de vez.</div>
      </section>

      <section class="{cls_sec('automod')}" id="aba-automod"><h2><span class="h2-ico">🤖</span>AutoMod</h2>
        <p class="aba-desc">Fiscalização automática das mensagens do servidor. Cada regra tem sua chavinha: tudo nasce desligado, você liga o que quiser. Você nunca é castigado.</p>
        {automod_html}
      </section>

      <section class="{cls_sec('bemvindos')}" id="aba-bemvindos"><h2><span class="h2-ico">👋</span>Bem-vindos</h2>
        <p class="aba-desc">A mensagem que ela manda quando alguém novo entra no servidor.</p><div class="grupo"><h3 class="grupo-titulo"><span class="g-ico">⚡</span>Ligar e onde mandar</h3></div>
        <div class="row"><span>Boas-vindas ligadas<small>Quando alguém novo entrar no servidor</small></span>
          <label class="switch"><input type="checkbox" name="bv_ligado" id="f-bv-ligado"{" checked" if bv.get('ligado') else ""}>
          <span class="slider"></span></label></div>
        <div class="off-note" id="bv-off">⚠️ Está desligado — liga a chave acima pra valer.</div>
        <label>Canal de boas-vindas (ID ou nome do canal)</label>
        <input type="text" name="bv_canal" id="f-bv-canal" value="{esc(bv.get('canal',''))}" placeholder="ex.: bem-vindos">
        
        <label>Estilo das boas-vindas</label>
        <select name="bv_estilo" id="f-bv-estilo">
          <option value="imagem"{" selected" if bv_estilo == "imagem" else ""}>Só o cartão (imagem), sem embed</option>
          <option value="embed"{" selected" if bv_estilo == "embed" else ""}>Só o embed (caixinha colorida)</option>
          <option value="ambos"{" selected" if bv_estilo == "ambos" else ""}>Cartão + embed (os dois)</option>
        </select>
        <div class="hint">Escolhe o que ela manda. A prévia mostra só o que vai ser enviado.</div>
        <div class="bv-sticky" id="bv-sticky">
        <div id="pv-embed-wrap">
        <div class="prev-label">👀 Prévia do embed <span class="selo-exemplo">exemplo</span></div>
        <div class="discord">
          <div class="chan" id="pv-canal"># bem-vindos</div>
          <div class="dmsg">
            <div class="davatar" id="pv-davatar">🖤</div>
            <div style="min-width:0;flex:1">
              <span class="dname" id="pv-dnome">Clair</span><span class="appbadge">APP</span><span class="dtime">hoje às 12:00</span>
              <div class="embed" id="pv-embed">
                <div class="etxt">
                  <div class="etitle" id="pv-etitulo"></div>
                  <div class="edesc" id="pv-emensagem"></div>
                  <div class="efoot" id="pv-erodape"></div>
                </div>
                <div class="ethumb" id="pv-ethumb">👤</div>
              </div>
            </div>
          </div>
        </div>
        </div>
        <div id="pv-cartao-wrap">
          <div class="prev-label">👀 Prévia do cartão <span class="selo-exemplo">exemplo</span></div>
          <div class="discord">
            <div class="chan" id="pv-canal-cartao"># bem-vindos</div>
            <div class="dmsg">
              <div class="davatar" id="pv-cartao-avatar">🖤</div>
              <div style="min-width:0;flex:1">
                <span class="dname" id="pv-cartao-dnome">Clair</span><span class="appbadge">APP</span><span class="dtime">hoje às 14:32</span>
                <div class="dtexto" id="pv-texto-imagem"></div>
                <div class="wcard" id="pv-cartao">
                  <div class="wcard-foto" id="pv-cartao-foto">👤</div>
                  <div class="wcard-textos" id="pv-cartao-textos">
                    <div class="wcard-cima" id="pv-cartao-cima"></div>
                    <div class="wcard-nome" id="pv-cartao-nome">Nome da pessoa</div>
                    <div class="wcard-baixo" id="pv-cartao-baixo"></div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
        </div>
        <details class="bloco" id="bloco-embed" open><summary>✉️ Embed (caixinha colorida)</summary><div class="bloco-corpo">
        <label>Título do embed</label>
        <input type="text" name="bv_titulo" id="f-bv-titulo" maxlength="256" value="{esc(bv.get('titulo',''))}">
        {chips("f-bv-titulo")}
        <label>Mensagem do embed</label>
        <textarea name="bv_mensagem" id="f-bv-mensagem" maxlength="2000">{esc(bv.get('mensagem',''))}</textarea>
        {chips("f-bv-mensagem")}
        <label>Cor do embed</label>
        <input type="color" name="bv_cor" id="f-bv-cor" value="{esc(bv.get('cor','#e11d2e'))}" style="height:48px;padding:4px">
        
        <label>Texto do rodapé</label>
        <input type="text" name="bv_rodape" id="f-bv-rodape" maxlength="256" value="{esc(bv.get('rodape',''))}">
        {chips("f-bv-rodape")}
        <div class="row"><span>Mostrar foto do membro<small>Foto de perfil dele dentro do embed</small></span>
          <label class="switch"><input type="checkbox" name="bv_foto" id="f-bv-foto"{" checked" if bv.get('mostrar_foto') else ""}>
          <span class="slider"></span></label></div>
        </div></details>
        <details class="bloco" id="bloco-cartao" open><summary>🖼️ Cartão de imagem</summary><div class="bloco-corpo">
        <label>Mensagem de texto que vai junto da imagem</label>
        <textarea name="bv_mensagem_texto" id="f-bv-mensagem-texto" maxlength="2000">{esc(bv.get('mensagem_texto',''))}</textarea>
        {chips("f-bv-mensagem-texto")}
        <div class="hint">Deixa vazio se quiser só o cartãozinho, sem texto nenhum junto.</div>
        
        <label>Imagem de fundo do cartão</label>
        <input type="file" name="bv_cartao_fundo" id="f-bv-cartao-fundo" accept="image/*">
        <div class="hint">Até 2 MB. Vazio mantém o atual.</div>
        <label>Texto de cima do cartão</label>
        <input type="text" name="bv_cartao_texto_cima" id="f-bv-cartao-cima" maxlength="100" value="{esc(bv.get('cartao_texto_cima',''))}">
        {chips("f-bv-cartao-cima")}
        <label>Texto de baixo do cartão</label>
        <input type="text" name="bv_cartao_texto_baixo" id="f-bv-cartao-baixo" maxlength="200" value="{esc(bv.get('cartao_texto_baixo',''))}">
        {chips("f-bv-cartao-baixo")}
        
        <label>Cor do texto do cartão</label>
        <input type="color" name="bv_cartao_cor_texto" id="f-bv-cartao-cor" value="{esc(bv_cor_texto)}" style="height:48px;padding:4px">
        <label>Tamanho do cartão</label>
        <select name="bv_cartao_tamanho" id="f-bv-cartao-tamanho">{bv_tamanho_opts}</select>
        <label>Posição da foto de quem entra</label>
        <select name="bv_cartao_foto_posicao" id="f-bv-foto-posicao">{bv_posicao_opts}</select>
        <label>Formato da foto</label>
        <select name="bv_cartao_foto_formato" id="f-bv-foto-formato">{bv_formato_opts}</select>
        <label>Tamanho da foto <span class="ajuste-valor" id="val-foto-tamanho"></span></label>
        <input type="range" name="bv_cartao_foto_tamanho" id="f-bv-foto-tamanho" min="30" max="90" step="1" value="{bv_foto_tamanho}">
        <div class="row"><span>Borda na foto<small>Contorno colorido em volta da foto de quem entra</small></span>
          <label class="switch"><input type="checkbox" name="bv_cartao_borda_ligada" id="f-bv-borda-ligada"{" checked" if bv_borda_ligada else ""}>
          <span class="slider"></span></label></div>
        <div id="bv-borda-ajustes">
        <label>Cor da borda</label>
        <input type="color" name="bv_cartao_borda_cor" id="f-bv-borda-cor" value="{esc(bv_borda_cor)}" style="height:48px;padding:4px">
        <label>Grossura da borda <span class="ajuste-valor" id="val-borda-grossura"></span></label>
        <input type="range" name="bv_cartao_borda_grossura" id="f-bv-borda-grossura" min="0" max="24" step="1" value="{bv_borda_grossura}">
        </div>
        </div></details>
        <details class="bloco"><summary>💌 Privado</summary><div class="bloco-corpo">
        <div class="row" style="margin-top:14px"><span>Mensagem no privado<small>Ela manda boas-vindas no privado do membro novo</small></span>
          <label class="switch"><input type="checkbox" name="bv_dm_ligado" id="f-bv-dm"{" checked" if bv.get('dm_ligado') else ""}>
          <span class="slider"></span></label></div>
        <label>Texto da mensagem no privado</label>
        <textarea name="bv_dm_mensagem" id="f-bv-dm-msg" maxlength="2000">{esc(bv.get('dm_mensagem',''))}</textarea>
        {chips("f-bv-dm-msg")}
        <div id="pv-dm-wrap">
          <div class="prev-label">Prévia do privado</div>
          <div class="dmp">
            <div class="dmsg">
              <div class="davatar" id="pv-dm-avatar">🖤</div>
              <div style="min-width:0;flex:1">
                <span class="dname" id="pv-dm-nome">Clair</span><span class="appbadge">APP</span><span class="dtime">hoje às 12:00</span>
                <div class="edesc" id="pv-dm-texto" style="white-space:pre-wrap;margin-top:2px"></div>
              </div>
            </div>
          </div>
        </div>
        </div></details>
        <details class="bloco" open><summary>🧪 Teste</summary><div class="bloco-corpo">
          <label>Canal do teste (ID ou nome do canal)</label>
          <input type="text" name="bv_teste_canal" id="f-bv-teste-canal" value="{esc(teste_canal)}" placeholder="ex.: bem-vindos">
          <div class="hint">Ela manda de verdade nesse canal, com você de exemplo.</div>
          <input type="hidden" name="acao" id="f-acao" value="">
          <button class="btn teste" type="submit" name="acao" value="teste" id="btn-teste">🧪 Enviar teste no servidor</button>
          <div class="hint">Salva como está na tela e manda em poucos segundos.</div>
        </div></details>
      </section>


      {aba_servidores_html}
      {aba_emojis_html}

      <div class="hint" style="text-align:center;margin-top:16px">
        Depois de salvar, ela pega as mudanças sozinha em poucos segundos.
        <br><a href="/sair">Sair</a></div>
      <div class="savebar"><button class="btn" type="submit" id="btn-salvar">💾 Salvar</button></div>
    </form>
    <script>
    var IDIOMA_SITE = "{idioma_site}";
    var TRADUCOES_SITE = {json.dumps(TRADUCOES_SITE, ensure_ascii=False)};
    function idiomaSiteAtual(){{var s=document.getElementById("f-idioma-site");return (s?s.value:IDIOMA_SITE)==="en"?"en":"pt"}}
    function aplicarIdiomaSite(){{
      var en = idiomaSiteAtual()==="en";
      document.documentElement.lang = en ? "en" : "pt-BR";
      var ignorar = "script,style,textarea,.editor-visual,.pcard,.discord,.dmp";
      var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      var nos = [];
      while(walker.nextNode()) nos.push(walker.currentNode);
      nos.forEach(function(no){{
        var pai = no.parentElement;
        if(!pai || pai.closest(ignorar)) return;
        if(no._ptOriginal===undefined) no._ptOriginal = no.nodeValue;
        var original = no._ptOriginal;
        var limpo = original.trim();
        if(en && TRADUCOES_SITE[limpo]){{
          no.nodeValue = original.replace(limpo, TRADUCOES_SITE[limpo]);
        }}else{{
          no.nodeValue = original;
        }}
      }});
      document.querySelectorAll("[placeholder],[title],[aria-label],[data-placeholder]").forEach(function(el){{
        if(el.closest("textarea")) return;
        ["placeholder","title","aria-label","data-placeholder"].forEach(function(attr){{
          if(!el.hasAttribute(attr)) return;
          var chave = "_pt_"+attr.replace(/-/g,"_");
          if(el[chave]===undefined) el[chave] = el.getAttribute(attr);
          var original = el[chave];
          el.setAttribute(attr, (en && TRADUCOES_SITE[original]) ? TRADUCOES_SITE[original] : original);
        }});
      }});
    }}
    var FOTO_ATUAL = "{foto_src}", BANNER_ATUAL = "{banner_src}", CARTAO_ATUAL = "{cartao_src}";
    var EMOJIS_ESTADO = {emojis_json};
    function $(id){{return document.getElementById(id)}}
    function vars(t){{return (t||"").split("{{membro}}").join('<span class="mention">@NomeDaPessoa</span>')
      .split("{{servidor}}").join("My World Maiden").split("{{quantidade}}").join("42")
      .split("{{convidado_por}}").join('<span class="mention">@Gabriel</span>')
      .split("{{convites}}").join("7").split("{{hora}}").join("14:32")}}
    function varsCartao(t){{return (t||"").split("{{membro}}").join("Nome da pessoa")
      .split("{{servidor}}").join("My World Maiden").split("{{quantidade}}").join("42")
      .split("{{convidado_por}}").join("@Gabriel")
      .split("{{convites}}").join("7").split("{{hora}}").join("14:32")}}
    function escHtml(t){{var d=document.createElement("div");d.textContent=t||"";return d.innerHTML}}
    function setAvatar(el,src){{el.innerHTML = src ? '<img src="'+src+'" alt="">' : "🖤"}}
    {EDITOR_JS}
    var fotoSrc=FOTO_ATUAL, bannerSrc=BANNER_ATUAL, cartaoSrc=CARTAO_ATUAL;
    var fotoEscolhida=false, bannerEscolhido=false;
    var CORES={{online:"#23a55a",idle:"#f0b232",dnd:"#f23f43",invisible:"#80848e",streaming:"#9146ff"}};
    function emojiStatusHtml(){{
      return emojiValorHtml(($("f-emoji-status").value||"").trim());
    }}
    function atualizar(){{
      var username=$("f-nome").value||"Clair";
      var nome=($("f-nome-exibicao").value||"").trim()||username;
      $("pv-nome").textContent=nome; $("pv-dnome").textContent=nome; $("pv-dm-nome").textContent=nome;
      $("pv-cartao-dnome").textContent=nome;
      $("pv-username").textContent=username+"#1525";
      var transmitindo=$("f-status").value==="streaming";
      $("stream-campos").style.display=transmitindo?"block":"none";
      if(transmitindo){{
        $("pv-atividade").innerHTML=(idiomaSiteAtual()==="en"?"🟣 Streaming: ":"🟣 Transmitindo: ")+
          escHtml(($("f-stream-texto").value||"").trim()||$("f-atividade").value||(idiomaSiteAtual()==="en"?"live":"ao vivo"));
      }}else{{
        var atPv=primeiroEmojiAtividade($("f-atividade").value);
        var emojiPv=($("f-emoji-status").value||"").trim()||atPv.emoji;
        var visivelPv=emojiVisivelStatus(emojiPv);
        $("pv-atividade").innerHTML=(visivelPv?escHtml(visivelPv)+" ":"")+escHtml(atPv.texto);
      }}
      if(typeof atualizarBotaoEmojiStatus==="function") atualizarBotaoEmojiStatus();
      document.querySelectorAll("#dc-presenca button").forEach(function(b){{
        b.classList.toggle("ativo",b.dataset.status===$("f-status").value);
      }});
      $("pv-bio").innerHTML=renderBioHtml($("f-bio").value);
      atualizarContadores();
      $("pv-dot").style.background=CORES[$("f-status").value]||CORES.dnd;
      setAvatar($("pv-foto"),fotoSrc); setAvatar($("pv-davatar"),fotoSrc); setAvatar($("pv-dm-avatar"),fotoSrc);
      setAvatar($("pv-cartao-avatar"),fotoSrc);
      $("pv-banner").style.backgroundImage=bannerSrc?("url("+bannerSrc+")"):"";
      $("pv-canal").textContent="# "+($("f-bv-canal").value||"bem-vindos");
      $("pv-embed").style.borderLeftColor=$("f-bv-cor").value;
      $("pv-etitulo").innerHTML=vars(escHtml($("f-bv-titulo").value));
      $("pv-emensagem").innerHTML=vars(escHtml($("f-bv-mensagem").value));
      $("pv-erodape").innerHTML=vars(escHtml($("f-bv-rodape").value))+(idiomaSiteAtual()==="en"?" • today at 12:00":" • hoje às 12:00");
      $("pv-ethumb").style.display=$("f-bv-foto").checked?"flex":"none";
      var estilo=$("f-bv-estilo").value;
      $("pv-embed-wrap").style.display=(estilo==="embed"||estilo==="ambos")?"block":"none";
      $("pv-cartao-wrap").style.display=(estilo==="imagem"||estilo==="ambos")?"block":"none";
      $("bloco-embed").style.display=(estilo==="embed"||estilo==="ambos")?"block":"none";
      $("bloco-cartao").style.display=(estilo==="imagem"||estilo==="ambos")?"block":"none";
      $("pv-canal-cartao").textContent="# "+($("f-bv-canal").value||"bem-vindos");
      var textoImg=$("f-bv-mensagem-texto").value;
      $("pv-texto-imagem").innerHTML=vars(escHtml(textoImg));
      $("pv-texto-imagem").style.display=textoImg.trim()?"block":"none";
      $("pv-cartao").style.backgroundImage=cartaoSrc?("url("+cartaoSrc+")"):"";
      var corCartao=$("f-bv-cartao-cor").value||"#ffffff";
      $("pv-cartao-cima").textContent=varsCartao($("f-bv-cartao-cima").value);
      $("pv-cartao-baixo").textContent=varsCartao($("f-bv-cartao-baixo").value);
      $("pv-cartao-cima").style.color=corCartao;
      $("pv-cartao-nome").style.color=corCartao;
      $("pv-cartao-baixo").style.color=corCartao;
      // Ajustes do cartão na prévia: tamanho, posição/formato/tamanho da
      // foto e borda, do mesmo jeito que ela gera de verdade.
      var TAMANHOS={{"padrao":[1000,500],"grande":[1200,600],
                    "quadrado":[900,900],"alto":[800,1000]}};
      var tam=TAMANHOS[$("f-bv-cartao-tamanho").value]||TAMANHOS.padrao;
      var proporcao=tam[0]/tam[1];
      var cartao=$("pv-cartao");
      cartao.style.aspectRatio=tam[0]+" / "+tam[1];
      var largCartao=Math.min(172,Math.round(132*proporcao));
      cartao.style.width=largCartao+"px";
      cartao.style.marginLeft="auto"; cartao.style.marginRight="auto";
      var posicao=$("f-bv-foto-posicao").value;
      if(posicao==="centro"){{
        cartao.style.flexDirection="column";
        cartao.style.textAlign="center";
        cartao.style.justifyContent="center";
        $("pv-cartao-textos").style.alignItems="center";
      }}else{{
        cartao.style.flexDirection=(posicao==="direita")?"row-reverse":"row";
        cartao.style.textAlign="left";
        cartao.style.justifyContent="flex-start";
        $("pv-cartao-textos").style.alignItems="flex-start";
      }}
      var fotoPct=parseInt($("f-bv-foto-tamanho").value,10)||60;
      $("val-foto-tamanho").textContent="— "+fotoPct+(idiomaSiteAtual()==="en"?"% of the card height":"% da altura do cartão");
      var altCartao=largCartao/proporcao;
      var fotoPx=Math.max(24,Math.round(altCartao*fotoPct/100));
      var fotoEl=$("pv-cartao-foto");
      fotoEl.style.width=fotoPx+"px"; fotoEl.style.height=fotoPx+"px";
      fotoEl.style.fontSize=Math.max(14,Math.round(fotoPx*0.45))+"px";
      var formato=$("f-bv-foto-formato").value;
      fotoEl.style.borderRadius=(formato==="circulo")?"50%":
        (formato==="arredondado")?"22%":"6%";
      var bordaLigada=$("f-bv-borda-ligada").checked;
      var grossura=parseInt($("f-bv-borda-grossura").value,10)||0;
      $("val-borda-grossura").textContent="— "+grossura+" px";
      $("bv-borda-ajustes").style.opacity=bordaLigada?"1":"0.45";
      if(bordaLigada && grossura>0){{
        var bordaPx=Math.max(1,Math.round(grossura*largCartao/tam[0]));
        fotoEl.style.border=bordaPx+"px solid "+$("f-bv-borda-cor").value;
      }}else{{
        fotoEl.style.border="none";
      }}
      $("pv-dm-wrap").style.display=$("f-bv-dm").checked?"block":"none";
      $("pv-dm-texto").innerHTML=vars(escHtml($("f-bv-dm-msg").value));
      $("bv-off").style.display=$("f-bv-ligado").checked?"none":"block";
    }}
    document.querySelectorAll("input,textarea,select").forEach(function(el){{
      el.addEventListener("input",atualizar); el.addEventListener("change",atualizar);
    }});
    // Foto de celular tem varios MB: reduz antes de enviar, senao cada
    // salvamento reenvia a foto inteira e estoura no upload do celular.
    function comprimir(input,f,cb){{
      if(!f || !/^image\\//.test(f.type) || f.size<=400000 || !window.URL || !document.createElement("canvas").toBlob){{
        var r0=new FileReader(); r0.onload=function(){{cb(r0.result);atualizar()}}; r0.readAsDataURL(f); return;
      }}
      var url=URL.createObjectURL(f), img=new Image();
      img.onload=function(){{
        try{{
          var max=1200, esc=Math.min(1,max/Math.max(img.width,img.height));
          var c=document.createElement("canvas");
          c.width=Math.max(1,Math.round(img.width*esc)); c.height=Math.max(1,Math.round(img.height*esc));
          c.getContext("2d").drawImage(img,0,0,c.width,c.height);
          c.toBlob(function(blob){{
            URL.revokeObjectURL(url);
            if(blob && blob.size<f.size){{
              try{{
                var dt=new DataTransfer();
                dt.items.add(new File([blob],(f.name||"imagem").replace(/\\.[^.]*$/,"")+".jpg",{{type:"image/jpeg"}}));
                input.files=dt.files;
              }}catch(e){{}}
              cb(c.toDataURL("image/jpeg",0.85));
            }}else{{
              var r=new FileReader(); r.onload=function(){{cb(r.result);atualizar()}}; r.readAsDataURL(f); return;
            }}
            atualizar();
          }},"image/jpeg",0.85);
        }}catch(e){{
          var r=new FileReader(); r.onload=function(){{cb(r.result);atualizar()}}; r.readAsDataURL(f);
        }}
      }};
      img.onerror=function(){{
        var r=new FileReader(); r.onload=function(){{cb(r.result);atualizar()}}; r.readAsDataURL(f);
      }};
      img.src=url;
    }}
    function lerArquivo(input,cb){{input.addEventListener("change",function(){{
      var f=input.files&&input.files[0]; if(!f) return;
      comprimir(input,f,cb);
    }})}}
    lerArquivo($("f-bv-cartao-fundo"),function(v){{cartaoSrc=v}});
    // Prévia sempre com o perfil real do Discord: busca o perfil
    // publicado pela Clair ao abrir e a cada 30s. Se ele escolheu
    // foto/banner novo no editor, a escolha dele manda na prévia.
    function atualizarPerfilAtual(){{
      if(!window.fetch) return;
      fetch("/api/perfil-atual",{{credentials:"same-origin"}})
        .then(function(r){{return r.ok?r.json():null}})
        .then(function(d){{
          if(!d) return;
          var mudou=false;
          if(!fotoEscolhida && (d.foto_url||"")!==fotoSrc){{
            fotoSrc=d.foto_url||""; mudou=true;
          }}
          if(!bannerEscolhido && (d.banner_url||"")!==bannerSrc){{
            bannerSrc=d.banner_url||""; mudou=true;
          }}
          if(mudou) atualizar();
        }}).catch(function(){{}});
    }}
    atualizarPerfilAtual();
    setInterval(atualizarPerfilAtual,30000);
    // ----- Editor de recorte (foto circular e banner largo) -----
    // Arrastar com o dedo/mouse, zoom no slider ou na pinça. O recorte
    // final é gerado no navegador e substitui o arquivo: só ele é
    // enviado, leve, do encaixe exato que ele viu.
    function editorRecorte(cfg){{
      var input=$(cfg.input), editor=$(cfg.editor), palco=$(cfg.palco),
          img=$(cfg.img), zoom=$(cfg.zoom);
      var natW=0, natH=0, escala=1, ox=0, oy=0, timer=null;
      var ponteiros={{}}, pincaDist=0;
      function base(){{
        var r=palco.getBoundingClientRect();
        return {{w:r.width,h:r.height,
                 s:Math.max(r.width/natW,r.height/natH)}};
      }}
      function limitar(){{
        var b=base(), w=natW*b.s*escala, h=natH*b.s*escala;
        ox=Math.min(0,Math.max(b.w-w,ox));
        oy=Math.min(0,Math.max(b.h-h,oy));
      }}
      function desenhar(){{
        var b=base();
        img.style.width=(natW*b.s*escala)+"px";
        img.style.height=(natH*b.s*escala)+"px";
        img.style.transform="translate("+ox+"px,"+oy+"px)";
      }}
      function aplicar(){{
        if(!natW) return;
        var b=base(), k=b.s*escala;
        var c=document.createElement("canvas");
        c.width=cfg.outW; c.height=cfg.outH;
        c.getContext("2d").drawImage(img,
          -ox/k,-oy/k,b.w/k,b.h/k,0,0,cfg.outW,cfg.outH);
        var dataUrl=c.toDataURL("image/jpeg",0.88);
        cfg.preview(dataUrl); atualizar();
        c.toBlob(function(blob){{
          if(!blob) return;
          try{{
            var dt=new DataTransfer();
            dt.items.add(new File([blob],cfg.arquivo,{{type:"image/jpeg"}}));
            input.files=dt.files;
          }}catch(e){{}}
        }},"image/jpeg",0.88);
      }}
      function agendarAplicar(){{
        if(timer) clearTimeout(timer);
        timer=setTimeout(aplicar,250);
      }}
      input.addEventListener("change",function(){{
        var f=input.files&&input.files[0]; if(!f) return;
        var url=URL.createObjectURL(f), teste=new Image();
        teste.onload=function(){{
          natW=teste.naturalWidth; natH=teste.naturalHeight;
          escala=1; zoom.value="1";
          editor.style.display="block";
          img.src=url;
          // Espera o palco ter tamanho na tela pra centralizar.
          requestAnimationFrame(function(){{
            var b=base();
            ox=(b.w-natW*b.s)/2; oy=(b.h-natH*b.s)/2;
            limitar(); desenhar(); aplicar();
          }});
        }};
        teste.onerror=function(){{
          // Sem conseguir abrir no editor: caminho antigo (comprime).
          comprimir(input,f,function(v){{cfg.preview(v)}});
        }};
        teste.src=url;
      }});
      zoom.addEventListener("input",function(){{
        var b=base(), cx=b.w/2, cy=b.h/2, antes=escala;
        escala=parseFloat(zoom.value)||1;
        ox=cx-(cx-ox)*(escala/antes); oy=cy-(cy-oy)*(escala/antes);
        limitar(); desenhar(); agendarAplicar();
      }});
      palco.addEventListener("pointerdown",function(e){{
        palco.setPointerCapture(e.pointerId);
        ponteiros[e.pointerId]={{x:e.clientX,y:e.clientY}};
        var ids=Object.keys(ponteiros);
        if(ids.length===2){{
          var a=ponteiros[ids[0]], d=ponteiros[ids[1]];
          pincaDist=Math.hypot(a.x-d.x,a.y-d.y);
        }}
        e.preventDefault();
      }});
      palco.addEventListener("pointermove",function(e){{
        var p=ponteiros[e.pointerId]; if(!p) return;
        var ids=Object.keys(ponteiros);
        if(ids.length===2){{
          ponteiros[e.pointerId]={{x:e.clientX,y:e.clientY}};
          var a=ponteiros[ids[0]], d=ponteiros[ids[1]];
          var dist=Math.hypot(a.x-d.x,a.y-d.y);
          if(pincaDist>0 && dist>0){{
            var b=base(), cx=b.w/2, cy=b.h/2, antes=escala;
            escala=Math.min(3,Math.max(1,escala*dist/pincaDist));
            zoom.value=String(escala);
            ox=cx-(cx-ox)*(escala/antes); oy=cy-(cy-oy)*(escala/antes);
            limitar(); desenhar();
          }}
          pincaDist=dist;
        }}else{{
          ox+=e.clientX-p.x; oy+=e.clientY-p.y;
          ponteiros[e.pointerId]={{x:e.clientX,y:e.clientY}};
          limitar(); desenhar();
        }}
        e.preventDefault();
      }});
      function soltar(e){{
        delete ponteiros[e.pointerId];
        if(!Object.keys(ponteiros).length) agendarAplicar();
      }}
      palco.addEventListener("pointerup",soltar);
      palco.addEventListener("pointercancel",soltar);
      window.addEventListener("resize",function(){{
        if(natW && editor.style.display!=="none"){{limitar();desenhar()}}
      }});
    }}
    editorRecorte({{input:"f-foto",editor:"editor-foto",palco:"palco-foto",
      img:"recorte-img-foto",zoom:"zoom-foto",outW:512,outH:512,
      arquivo:"foto-clair.jpg",preview:function(v){{fotoSrc=v;fotoEscolhida=true}}}});
    editorRecorte({{input:"f-banner",editor:"editor-banner",palco:"palco-banner",
      img:"recorte-img-banner",zoom:"zoom-banner",outW:960,outH:320,
      arquivo:"banner-clair.jpg",preview:function(v){{bannerSrc=v;bannerEscolhido=true}}}});
    document.querySelectorAll(".varchip").forEach(function(b){{
      b.addEventListener("click",function(){{
        var campo=$(b.dataset.target); if(!campo) return;
        var varTxt=b.dataset.var;
        var ini=(campo.selectionStart==null?campo.value.length:campo.selectionStart);
        var fim=(campo.selectionEnd==null?ini:campo.selectionEnd);
        campo.value=campo.value.slice(0,ini)+varTxt+campo.value.slice(fim);
        campo.focus();
        var pos=ini+varTxt.length;
        try{{campo.setSelectionRange(pos,pos)}}catch(e){{}}
        atualizar();
      }});
    }});
    document.querySelectorAll("#tabs button").forEach(function(b){{
      b.addEventListener("click",function(){{
        document.querySelectorAll("#tabs button").forEach(function(x){{x.classList.remove("ativa")}});
        b.classList.add("ativa");
        document.querySelectorAll("section.card").forEach(function(x){{x.classList.remove("visivel")}});
        $("aba-"+b.dataset.aba).classList.add("visivel");
        $("f-aba").value=b.dataset.aba;
        window.scrollTo({{top:0,behavior:"smooth"}});
      }});
    }});
    var cmdBusca=$("cmd-busca");
    if(cmdBusca){{
      cmdBusca.addEventListener("input",function(){{
        var termo=cmdBusca.value.trim().toLowerCase()
          .normalize("NFD").replace(/[\\u0300-\\u036f]/g,"");
        var achou=0;
        document.querySelectorAll("[data-cmd-grupo]").forEach(function(grupo){{
          var visiveis=0;
          grupo.querySelectorAll(".cmd-item").forEach(function(item){{
            var texto=(item.dataset.busca||"")
              .normalize("NFD").replace(/[\\u0300-\\u036f]/g,"");
            var mostra=!termo || texto.indexOf(termo)!==-1;
            item.style.display=mostra?"":"none";
            if(mostra){{visiveis++;achou++;}}
          }});
          grupo.style.display=visiveis?"":"none";
        }});
        var vazio=$("cmd-vazio");
        if(vazio) vazio.style.display=achou?"none":"block";
      }});
    }}
    var acaoAtual="";
    $("btn-teste").addEventListener("click",function(){{acaoAtual="teste";$("f-acao").value="teste"}});
    $("btn-salvar").addEventListener("click",function(){{acaoAtual="";$("f-acao").value=""}});
    var toastTimer=null;
    function mostrarToast(texto,erro){{
      var t=$("toast"); if(!t) return;
      t.textContent=(erro?"⚠️ ":"✓ ")+texto;
      t.style.display="block";
      t.style.background=erro?"#2b0d12":"#12261a";
      t.style.borderColor=erro?"#7d1a28":"#2f9e5f";
      t.style.color=erro?"#ffb3ba":"#c9f5d8";
      if(toastTimer) clearTimeout(toastTimer);
      toastTimer=setTimeout(function(){{t.style.display="none"}},5000);
    }}
    $("form").addEventListener("submit",function(e){{
      $("f-pos").value=Math.round(window.scrollY||0);
      var teste = acaoAtual==="teste" || $("f-acao").value==="teste" ||
                  (e.submitter && e.submitter.value==="teste");
      // Sem fetch/FormData (navegador muito antigo): envio normal, rota antiga.
      if(!window.fetch || !window.FormData) return;
      // Daqui pra frente NUNCA recarrega a página: ele fica na mesma aba,
      // na mesma posição, e só aparece a confirmação.
      e.preventDefault();
      var grandes=[];
      ["f-foto","f-banner","f-bv-cartao-fundo"].forEach(function(id){{
        var inp=$(id), f=inp&&inp.files&&inp.files[0];
        if(f && f.size>2*1024*1024) grandes.push(f.name+" ("+(f.size/1048576).toFixed(1)+" MB)");
      }});
      if(grandes.length){{
        mostrarToast("Imagem grande demais: "+grandes.join(", ")+". Escolhe uma de ate 2 MB.", true);
        return;
      }}
      var btn = teste ? $("btn-teste") : $("btn-salvar");
      var outro = teste ? $("btn-salvar") : $("btn-teste");
      var textoOriginal = btn.textContent;
      // Mesmo id nas tentativas: se a 1ª chegou no site mas a resposta se
      // perdeu, a 2ª não pede o teste de novo (o servidor reconhece o id).
      var pedidoId = Date.now().toString(36) + Math.random().toString(36).slice(2,10);
      btn.disabled=true; outro.disabled=true;
      btn.textContent = teste ? (idiomaSiteAtual()==="en"?"Requesting test…":"Pedindo teste…") : (idiomaSiteAtual()==="en"?"Saving…":"Salvando…");
      function tentar(vez){{
        var fd = new FormData($("form"));
        ["foto","banner","bv_cartao_fundo"].forEach(function(nome){{
          var f=fd.get(nome);
          if(f && !f.size) fd.delete(nome);
        }});
        fd.set("acao", teste ? "teste" : "");
        fd.set("aba_atual", $("f-aba").value);
        fd.set("pedido_id", pedidoId);
        var opcoes = {{method:"POST",body:fd,credentials:"same-origin",
                        headers:{{"X-Clair-Fetch":"1"}}}};
        // Timeout generoso: o site grátis pode demorar ~1 min pra acordar.
        var timer = null;
        if(window.AbortController){{
          var ctrl = new AbortController();
          opcoes.signal = ctrl.signal;
          timer = setTimeout(function(){{ctrl.abort()}}, 75000);
        }}
        return fetch("/salvar", opcoes)
          .then(function(r){{
            if(timer) clearTimeout(timer);
            return r.text().then(function(txt){{
              var d=null; try{{d=JSON.parse(txt)}}catch(e){{}}
              if(!d) throw {{respostaInvalida:true,status:r.status}};
              return {{ok:r.ok,d:d}};
            }});
          }})
          .catch(function(erro){{
            if(timer) clearTimeout(timer);
            if(erro && erro.respostaInvalida) throw erro;
            // Falha de rede/timeout: tenta mais 1 vez sozinho.
            if(vez < 2){{
              btn.textContent = idiomaSiteAtual()==="en"?"Trying again…":"Tentando de novo…";
              return new Promise(function(resolve){{setTimeout(resolve, 2000)}})
                .then(function(){{return tentar(vez + 1)}});
            }}
            throw erro;
          }});
      }}
      tentar(1)
        .then(function(res){{
          if(res.ok && res.d && res.d.ok){{
            ["f-foto","f-banner","f-bv-cartao-fundo"].forEach(function(id){{
              var inp=$(id); if(inp) inp.value="";
            }});
            ["editor-foto","editor-banner"].forEach(function(id){{
              var ed=$(id); if(ed) ed.style.display="none";
            }});
            if(res.d.perfil){{
              if(res.d.perfil.bio!=null) $("f-bio").value=res.d.perfil.bio;
              if(res.d.perfil.atividade!=null) $("f-atividade").value=res.d.perfil.atividade;
              if(res.d.perfil.emoji_status!=null) $("f-emoji-status").value=res.d.perfil.emoji_status;
              if(typeof renderizarEditor==="function"){{
                renderizarEditor($("f-bio"));
                renderizarEditor($("f-atividade"));
              }}
              if(typeof renderStatusEmojis==="function")
                renderStatusEmojis();
              atualizar();
            }}
            limparRascunho();
            $("rascunho-aviso").style.display="none";
            mostrarToast(res.d.mensagem || (teste ?
              (idiomaSiteAtual()==="en"?"Test requested! She'll send it in a few seconds 🖤":"Teste pedido! Ela manda em poucos segundos 🖤") :
              (idiomaSiteAtual()==="en"?"Saved! She'll pick it up in a few seconds 🖤":"Salvo! Ela pega em poucos segundos 🖤")));
          }}else{{
            mostrarToast((res.d && res.d.erro) || (idiomaSiteAtual()==="en"?"Couldn't save. Try again.":"Não consegui salvar. Tenta de novo."), true);
          }}
        }})
        .catch(function(erro){{
          if(erro && erro.respostaInvalida){{
            mostrarToast("O site respondeu estranho (erro "+erro.status+"), " +
              "provavelmente ele estava acordando ou atualizando. " +
              "Espera uns segundos e aperta de novo.", true);
          }}else{{
            mostrarToast("Não consegui falar com o site agora — pode ser a internet " +
              "ou o site acordando. Espera uns segundos e aperta de novo; " +
              "o que você escreveu continua aqui.", true);
          }}
        }})
        .then(function(){{
          btn.disabled=false; outro.disabled=false;
          btn.textContent=textoOriginal;
          acaoAtual=""; $("f-acao").value="";
        }});
    }});

    // ----- Aba Emojis: grade, copiar codigo e mandar no canal -----
    var EMOJIS_ESTADO = {emojis_json};
    function emojiItemHtml(item, tipo){{
      var img = /\\.json($|\\?)/.test(item.url) ? '<div style="font-size:2.4rem">🎨</div>'
        : '<img src="'+escHtml(item.url)+'" alt="" loading="lazy">';
      var botoes = tipo==="emoji"
        ? '<button type="button" data-acao-emoji="copiar" data-codigo="'+escHtml(item.codigo||"")+'">📋 Copiar código</button>'
        : "";
      botoes += '<button type="button" data-acao-emoji="enviar" data-tipo="'+tipo+'" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-codigo="'+escHtml(item.codigo||"")+'">📨 Mandar no canal</button>';
      if(tipo==="emoji"){{
        botoes += '<button type="button" data-acao-emoji="status" data-tipo="emoji" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-codigo="'+escHtml(item.codigo||"")+'">✨ Usar no status</button>';
        botoes += '<button type="button" data-acao-emoji="bio" data-tipo="emoji" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-codigo="'+escHtml(item.codigo||"")+'">🖤 Colocar na bio</button>';
      }}
      return '<div class="emoji-item">'+img+
        '<div class="enome">'+escHtml(item.nome)+'</div>'+
        (item.animado?'<div class="eanim">animado</div>':"")+
        '<div class="eserv">'+escHtml(item.servidor||"")+'</div>'+botoes+'</div>';
    }}
    // Seletor de emoji do status, estilo tabelinha do Discord:
    // frequentes + servidores dela + busca pública na internet
    // (emoji.gg) enquanto digita. Escolher põe o emoji do lado do
    // texto do status (campo separado), nunca dentro do texto.
    var EMOJIS_FREQUENTES=[
      ["❤️","coração","coracao heart amor love"],["🖤","coração preto","coracao preto black heart"],
      ["😈","diabinho","diabo devil demon"],["🔥","fogo","fogo fire flame"],
      ["✨","brilho","brilho sparkles estrela"],["🌙","lua","lua moon noite"],
      ["⭐","estrela","estrela star"],["👑","coroa","coroa crown rei rainha"],
      ["🌸","flor","flor flower sakura cerejeira"],["🦋","borboleta","borboleta butterfly"],
      ["🐱","gato","gato cat"],["🐶","cachorro","cachorro dog"],
      ["😴","sono","sono sleep cansado"],["😢","chorando","chorando cry triste"],
      ["😂","rindo","rindo laugh alegria"],["😍","apaixonado","apaixonado amor love olhos"],
      ["🥺","pidão","pidao pleading fofo"],["😎","legal","legal cool oculos"],
      ["🤔","pensando","pensando thinking"],["🙏","por favor","por favor please obrigado"],
      ["👍","joinha","joinha like legal"],["👎","negativo","negativo dislike"],
      ["🎮","jogo","jogo game controle"],["🎧","fone","fone musica music headphone"],
      ["🎵","música","musica music nota"],["🍰","bolo","bolo cake doce"],
      ["☕","café","cafe coffee"],["🍓","morango","morango strawberry"],
      ["🌹","rosa","rosa rose flor"],["💀","caveira","caveira skull morte"],
      ["👻","fantasma","fantasma ghost"],["🎃","abóbora","abobora pumpkin halloween"],
      ["⚡","raio","raio lightning energia"],["🌈","arco-íris","arco iris rainbow"],
      ["☀️","sol","sol sun"],["🌊","onda","onda wave mar praia"],
      ["🍀","trevo","trevo sorte luck"],["💎","diamante","diamante diamond gema"],
      ["🔮","bola de cristal","cristal magia magic"],["🗡️","espada","espada sword adaga"],
      ["🛡️","escudo","escudo shield"],["🏆","troféu","trofeu trophy vitoria"],
      ["🎉","festa","festa party confete"],["🎁","presente","presente gift"],
      ["📚","livros","livro book estudo"],["✏️","lápis","lapis pencil escrever"],
      ["💤","zzz","zzz sono dormindo"],["👀","olhos","olhos eyes olhando"],
      ["🫂","abraço","abraco hug"],["🤝","aperto de mão","aperto mao handshake acordo"]
    ];
    var statusBuscaPublicos=[], statusBuscaTermo="", statusBuscaSeq=0,
        statusBuscaTimer=null, statusBuscaBuscando=false;
    function textoEs(en,pt){{return idiomaSiteAtual()==="en"?en:pt}}
    function botaoStatusEmoji(x,valor,origem){{
      var atual=($("f-emoji-status").value||"").trim();
      return '<button type="button" title="'+escHtml(x.nome)+
        (x.animado?" (animado)":"")+" — "+escHtml(origem)+
        '" data-valor-status="'+escHtml(valor)+'"'+
        (valor===atual?' class="escolhido"':"")+
        '><img src="'+escHtml(x.url)+'" alt="'+escHtml(x.nome)+
        '" loading="lazy"></button>';
    }}
    function secaoStatusEmoji(titulo,botoes){{
      if(!botoes) return "";
      return '<div class="es-secao">'+escHtml(titulo)+'</div>'+
        '<div class="emoji-status-grade es-grade">'+botoes+'</div>';
    }}
    function renderStatusEmojis(){{
      var caixa=$("emoji-status-secoes"); if(!caixa) return;
      var buscaEl=$("emoji-status-busca");
      var termoBruto=buscaEl?(buscaEl.value||"").trim():"";
      var termo=semAcento(termoBruto);
      var st=$("emoji-status-busca-status");
      var atual=($("f-emoji-status").value||"").trim();
      var frequentes=EMOJIS_FREQUENTES.filter(function(e){{
        return !termo || semAcento(e[1]+" "+e[2]).indexOf(termo)>=0;
      }}).map(function(e){{
        return '<button type="button" title="'+escHtml(e[1])+
          '" data-valor-status="'+escHtml(e[0])+'"'+
          (e[0]===atual?' class="escolhido"':"")+
          '><span class="es-comum">'+e[0]+'</span></button>';
      }}).join("");
      var doCatalogo=(EMOJIS_ESTADO.emojis||[]).filter(function(x){{
        return !termo || semAcento(x.nome).indexOf(termo)>=0;
      }}).slice(0,termo?40:80);
      var nomesCatalogo={{}};
      doCatalogo.forEach(function(x){{
        nomesCatalogo[normNomeEmoji(x.nome)]=true;
      }});
      var vistos={{}}, publicos=[];
      if(termo && statusBuscaTermo===termoBruto){{
        (statusBuscaPublicos||[]).forEach(function(x){{
          var n=normNomeEmoji(x.nome);
          if(!n || n.length<2 || n.length>32 || vistos[n] ||
             nomesCatalogo[n]) return;
          vistos[n]=true; publicos.push(x);
        }});
        publicos=publicos.slice(0,60);
      }}
      caixa.innerHTML=
        secaoStatusEmoji(textoEs("Frequently used","Frequentes"),frequentes)+
        secaoStatusEmoji(textoEs("From her servers","Dos servidores dela"),
          doCatalogo.map(function(x){{
            return botaoStatusEmoji(x,x.codigo||"",
              x.servidor||textoEs("her server","servidor dela"));
          }}).join(""))+
        secaoStatusEmoji(textoEs("From the internet (emoji.gg)",
                                 "Da internet (emoji.gg)"),
          publicos.map(function(x){{
            return botaoStatusEmoji(x,":"+normNomeEmoji(x.nome)+":",
              textoEs("public","público"));
          }}).join(""));
      if(st){{
        if(!termo){{
          st.textContent=textoEs(
            "Type the emoji name: results show as you type. English finds more, like cat, pepe or heart.",
            "Digita o nome do emoji: aparece enquanto digita. Em inglês acha mais, tipo cat, pepe ou heart.");
        }}else if(statusBuscaBuscando && statusBuscaTermo!==termoBruto){{
          st.textContent=textoEs("Searching the internet for '",
            "Buscando na internet por '")+termoBruto+"'…";
        }}else if(!frequentes && !doCatalogo.length && !publicos.length){{
          st.textContent=textoEs("No emoji named '",
            "Nenhum emoji com '")+termoBruto+textoEs(
            "'. Try another word — English finds more, like cat, pepe or heart.",
            "'. Tenta outra palavra — em inglês acha mais, tipo cat, pepe ou heart.");
        }}else{{
          st.textContent=doCatalogo.length+textoEs(
            " from her servers and "," dos servidores dela e ")+
            publicos.length+textoEs(" from the internet for '",
            " da internet pra '")+termoBruto+textoEs(
            "'. Tap one to choose it.","'. Toca num pra escolher.");
        }}
      }}
    }}
    function buscarStatusPublicos(){{
      var buscaEl=$("emoji-status-busca"); if(!buscaEl) return;
      var termo=(buscaEl.value||"").trim();
      if(termo.length<2) return;
      var seq=++statusBuscaSeq;
      statusBuscaBuscando=true;
      renderStatusEmojis();
      fetch("/api/emojis/publicos?q="+encodeURIComponent(termo),
            {{credentials:"same-origin"}})
        .then(function(r){{return r.json().then(function(d){{
          return {{ok:r.ok,d:d}};}})}})
        .then(function(res){{
          if(seq!==statusBuscaSeq) return;
          statusBuscaBuscando=false;
          if(!res.ok || !res.d.ok)
            throw new Error((res.d&&res.d.erro)||"A busca falhou.");
          statusBuscaPublicos=res.d.itens||[];
          statusBuscaTermo=termo;
          statusBuscaPublicos.forEach(function(x){{
            var n=normNomeEmoji(x.nome);
            if(n && !PUBLICOS_POR_NOME[n]) PUBLICOS_POR_NOME[n]=x;
          }});
          renderStatusEmojis();
        }})
        .catch(function(erro){{
          if(seq!==statusBuscaSeq) return;
          statusBuscaBuscando=false;
          statusBuscaPublicos=[]; statusBuscaTermo=termo;
          renderStatusEmojis();
          var st=$("emoji-status-busca-status");
          if(st) st.textContent=(erro.message||textoEs(
            "Couldn't search the internet right now.",
            "Não consegui buscar na internet agora."))+textoEs(
            " Her server emojis are still here.",
            " Os dos servidores dela continuam aqui.");
        }});
    }}
    function nomeEmojiStatusAtual(v){{
      v=(v||"").trim(); if(!v) return "";
      var m=v.match(/^<a?:([A-Za-z0-9_]+):\\d+>$/);
      if(m) return ":"+m[1]+":";
      if(/^:[A-Za-z0-9_]+:$/.test(v)) return v;
      var comum=EMOJIS_FREQUENTES.filter(function(e){{return e[0]===v}})[0];
      return comum?comum[1]:v;
    }}
    function atualizarBotaoEmojiStatus(){{
      var campo=$("f-emoji-status"); if(!campo) return;
      var v=(campo.value||"").trim();
      var caixa=$("emoji-status-atual-emoji"),
          nome=$("emoji-status-atual-nome"),
          tirar=$("emoji-status-tirar");
      if(caixa) caixa.innerHTML=v?emojiValorHtml(v).trim():"🙂";
      if(nome) nome.textContent=v?nomeEmojiStatusAtual(v)
        :textoEs("Choose emoji","Escolher emoji");
      var abrirBtn=$("emoji-status-abrir");
      if(abrirBtn) abrirBtn.title=v?nomeEmojiStatusAtual(v)
        :textoEs("Status emoji","Emoji do status");
      if(tirar) tirar.disabled=!v;
    }}
    function tirarEmojiDoTextoAtividade(){{
      // Emoji do status é do lado do texto, nunca dentro: se ficou
      // um :nome:/código antigo dentro da atividade, sai daí pra
      // não voltar sozinho ao salvar (o emoji bugado dele).
      var campo=$("f-atividade"); if(!campo) return;
      var limpo=primeiroEmojiAtividade(campo.value).texto;
      if(limpo===campo.value) return;
      campo.value=limpo;
      if(typeof renderizarEditor==="function") renderizarEditor(campo);
      campo.dispatchEvent(new Event("input",{{bubbles:true}}));
    }}
    function definirEmojiStatus(valor){{
      var campo=$("f-emoji-status"); if(!campo) return;
      campo.value=valor||"";
      tirarEmojiDoTextoAtividade();
      campo.dispatchEvent(new Event("input",{{bubbles:true}}));
      atualizarBotaoEmojiStatus(); renderStatusEmojis(); atualizar();
    }}
    document.querySelectorAll("#dc-presenca button").forEach(function(b){{
      b.addEventListener("click",function(){{
        var sel=$("f-status"); if(!sel) return;
        sel.value=b.dataset.status;
        sel.dispatchEvent(new Event("input",{{bubbles:true}}));
        sel.dispatchEvent(new Event("change",{{bubbles:true}}));
        atualizar();
      }});
    }});
    if($("emoji-status-abrir")) $("emoji-status-abrir").addEventListener("click",function(){{
      var painel=$("emoji-status-painel"); if(!painel) return;
      var abrir=painel.style.display==="none";
      painel.style.display=abrir?"block":"none";
      this.setAttribute("aria-expanded",abrir?"true":"false");
      if(abrir){{renderStatusEmojis();
        var busca=$("emoji-status-busca"); if(busca) busca.focus();}}
    }});
    if($("emoji-status-tirar")) $("emoji-status-tirar").addEventListener("click",function(){{
      definirEmojiStatus("");
    }});
    if($("emoji-status-busca")){{
      $("emoji-status-busca").addEventListener("input",function(){{
        if(statusBuscaTimer) clearTimeout(statusBuscaTimer);
        statusBuscaSeq++;
        statusBuscaBuscando=false;
        renderStatusEmojis();
        var termo=($("emoji-status-busca").value||"").trim();
        if(termo.length>=2)
          statusBuscaTimer=setTimeout(buscarStatusPublicos,450);
      }});
    }}
    if($("emoji-status-secoes")) $("emoji-status-secoes").addEventListener("click",function(e){{
      var b=e.target.closest("button[data-valor-status]"); if(!b) return;
      definirEmojiStatus(b.dataset.valorStatus);
      var painel=$("emoji-status-painel");
      if(painel) painel.style.display="none";
      var abrir=$("emoji-status-abrir");
      if(abrir) abrir.setAttribute("aria-expanded","false");
    }});
    function semAcento(t){{
      return (t||"").toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g,"");
    }}
    function renderEmojis(){{
      renderStatusEmojis();
      if(!$("aba-emojis")) return; // aba escondida por enquanto
      var buscaBruta=($("emoji-busca").value||"").trim();
      var busca=semAcento(buscaBruta);
      var emojis=(EMOJIS_ESTADO.emojis||[]).filter(function(x){{
        return !busca || semAcento(x.nome).indexOf(busca)>=0;}});
      var figs=(EMOJIS_ESTADO.figurinhas||[]).filter(function(x){{
        return !busca || semAcento(x.nome).indexOf(busca)>=0;}});
      $("emoji-grade").innerHTML=emojis.map(function(x){{return emojiItemHtml(x,"emoji")}}).join("");
      $("figurinha-grade").innerHTML=figs.map(function(x){{return emojiItemHtml(x,"figurinha")}}).join("");
      var st=$("emoji-status");
      if(!EMOJIS_ESTADO.atualizado_em){{
        st.textContent="A Clair ainda não mandou a lista. Espera uns segundos e toca em Atualizar lista.";
      }}else if(!(EMOJIS_ESTADO.emojis||[]).length && !(EMOJIS_ESTADO.figurinhas||[]).length){{
        st.innerHTML="Nenhum emoji nem figurinha nos servidores dela ainda. Pra adicionar: manda uma imagem pra ela no privado e fala <b>adiciona esse emoji</b> ou <b>adiciona essa figurinha</b>.";
      }}else if(busca && !emojis.length && !figs.length){{
        st.textContent="Nenhum emoji ou figurinha com '"+buscaBruta+"' nos servidores dela. "+
          "Tenta outra palavra — em inglês costuma achar mais, tipo cat ou pepe. "+
          "Apaga a busca pra ver todos, ou procura nos emojis públicos aqui embaixo.";
      }}else if(busca){{
        st.textContent=emojis.length+" emojis e "+figs.length+
          " figurinhas com '"+buscaBruta+"'.";
      }}else{{
        st.textContent=(EMOJIS_ESTADO.emojis||[]).length+" emojis e "+
          (EMOJIS_ESTADO.figurinhas||[]).length+" figurinhas que ela pode mandar.";
      }}
    }}
    function atualizarEmojis(){{
      return fetch("/api/emojis",{{credentials:"same-origin"}})
        .then(function(r){{return r.json()}})
        .then(function(d){{EMOJIS_ESTADO=d;renderEmojis();if(typeof converterEmojisPendentes==="function")converterEmojisPendentes();atualizar()}})
        .catch(function(){{}});
    }}
    if($("emoji-busca")) $("emoji-busca").addEventListener("input",renderEmojis);
    if($("emoji-atualizar")) $("emoji-atualizar").addEventListener("click",function(){{
      atualizarEmojis().then(function(){{mostrarToast("Lista atualizada 🖤")}});
    }});
    document.querySelectorAll("#tabs button").forEach(function(b){{
      if(b.dataset.aba==="emojis") b.addEventListener("click",atualizarEmojis);
    }});
    // Aba Servidores: busca a lista publicada pela Clair ao abrir a aba.
    function atualizarServidores(){{
      if(!window.fetch || !$("srv-lista")) return;
      fetch("/api/servidores",{{credentials:"same-origin"}})
        .then(function(r){{return r.ok?r.json():null}})
        .then(function(d){{
          if(!d) return;
          var lista=$("srv-lista"); lista.textContent="";
          var itens=d.servidores||[];
          if(!itens.length){{
            var v=document.createElement("div"); v.className="srv-vazio";
            v.textContent="Nenhum servidor na lista ainda.";
            lista.appendChild(v);
          }}
          itens.forEach(function(g){{
            var item=document.createElement("div"); item.className="srv-item";
            if(g.icone_url){{
              var img=document.createElement("img");
              img.className="srv-icone"; img.src=g.icone_url; img.alt="";
              item.appendChild(img);
            }}else{{
              var ico=document.createElement("div");
              ico.className="srv-icone"; ico.textContent="🏰";
              item.appendChild(ico);
            }}
            var txt=document.createElement("div");
            var nome=document.createElement("div");
            nome.className="srv-nome"; nome.textContent=g.nome||"";
            var meta=document.createElement("div");
            meta.className="srv-meta";
            meta.textContent="👥 "+(g.membros||0)+" membros"+
              (g.dono?(" · dono: "+g.dono):"");
            meta.appendChild(document.createElement("br"));
            meta.appendChild(document.createTextNode("ID: "+(g.id||"")));
            txt.appendChild(nome); txt.appendChild(meta);
            item.appendChild(txt); lista.appendChild(item);
          }});
          if(d.atualizado_em && $("srv-quando")){{
            var q=new Date(d.atualizado_em);
            if(!isNaN(q)) $("srv-quando").textContent=
              "Atualizado em "+q.toLocaleString("pt-BR",
                {{day:"2-digit",month:"2-digit",year:"numeric",
                  hour:"2-digit",minute:"2-digit"}})+
              ". Ela confere de novo a cada minuto.";
          }}
        }}).catch(function(){{}});
    }}
    document.querySelectorAll("#tabs button").forEach(function(b){{
      if(b.dataset.aba==="servidores")
        b.addEventListener("click",atualizarServidores);
    }});
    function copiarTexto(txt){{
      function ok(){{mostrarToast("Código copiado: "+txt)}}
      if(navigator.clipboard && navigator.clipboard.writeText){{
        navigator.clipboard.writeText(txt).then(ok).catch(function(){{copiarTextoFallback(txt,ok)}});
      }}else copiarTextoFallback(txt,ok);
    }}
    function copiarTextoFallback(txt,ok){{
      var ta=document.createElement("textarea"); ta.value=txt;
      ta.style.position="fixed"; ta.style.opacity="0";
      document.body.appendChild(ta); ta.select();
      try{{document.execCommand("copy"); ok()}}
      catch(e){{mostrarToast("Não consegui copiar. O código é "+txt,true)}}
      document.body.removeChild(ta);
    }}
    function emojiPublicoHtml(item){{
      return '<div class="emoji-item"><img src="'+escHtml(item.url)+'" alt="" loading="lazy">'+
        '<div class="enome">'+escHtml(item.nome)+'</div>'+
        (item.animado?'<div class="eanim">animado</div>':"")+
        '<div class="eserv">emoji.gg (público)</div>'+
        '<button type="button" data-acao-emoji="copiar" data-codigo="'+escHtml(item.url)+'">📋 Copiar link da imagem</button>'+
        '<button type="button" data-acao-emoji="enviar" data-tipo="publico" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-url="'+escHtml(item.url)+'">📨 Mandar no canal</button>'+
        '<button type="button" data-acao-emoji="status" data-tipo="publico" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-url="'+escHtml(item.url)+'">✨ Usar no status</button>'+
        '<button type="button" data-acao-emoji="bio" data-tipo="publico" data-id="'+escHtml(item.id)+'" data-nome="'+escHtml(item.nome)+'" data-url="'+escHtml(item.url)+'">🖤 Colocar na bio</button></div>';
    }}
    var buscaPublicaSeq=0, buscaPublicaTimer=null;
    function buscarPublicos(){{
      var termo=($("emoji-publico-busca").value||"").trim();
      var st=$("emoji-publico-status");
      var seq=++buscaPublicaSeq;
      if(!termo){{
        $("emoji-publico-grade").innerHTML="";
        st.textContent="Escreve um nome pra buscar, ex.: cat, pepe, anime.";
        return;
      }}
      st.textContent="Buscando '"+termo+"' no emoji.gg…";
      fetch("/api/emojis/publicos?q="+encodeURIComponent(termo),{{credentials:"same-origin"}})
        .then(function(r){{return r.json().then(function(d){{return {{ok:r.ok,d:d}}}})}})
        .then(function(res){{
          if(seq!==buscaPublicaSeq) return;
          if(!res.ok || !res.d.ok) throw new Error((res.d&&res.d.erro)||"A busca falhou.");
          $("emoji-publico-grade").innerHTML=(res.d.itens||[]).map(emojiPublicoHtml).join("");
          st.textContent=(res.d.itens||[]).length
            ? (res.d.itens.length+" emojis públicos achados pra '"+termo+"'. Toca em Mandar no canal, Usar no status ou Colocar na bio.")
            : "Nenhum emoji público com '"+termo+"'. Tenta outra palavra — em inglês costuma achar mais, tipo cat, pepe ou heart.";
        }})
        .catch(function(erro){{
          if(seq!==buscaPublicaSeq) return;
          st.textContent=erro.message||"Não consegui buscar agora. Tenta de novo daqui a pouco.";
        }});
    }}
    if($("emoji-publico-btn")) $("emoji-publico-btn").addEventListener("click",buscarPublicos);
    if($("emoji-publico-busca")) $("emoji-publico-busca").addEventListener("input",function(){{
      if(buscaPublicaTimer) clearTimeout(buscaPublicaTimer);
      var termo=($("emoji-publico-busca").value||"").trim();
      if(!termo){{
        buscaPublicaSeq++;
        $("emoji-publico-grade").innerHTML="";
        $("emoji-publico-status").textContent="";
        return;
      }}
      if(termo.length<2){{
        $("emoji-publico-status").textContent="Continua digitando… com 2 letras eu já busco.";
        return;
      }}
      buscaPublicaTimer=setTimeout(buscarPublicos,700);
    }});
    if($("emoji-codigo-btn")) $("emoji-codigo-btn").addEventListener("click",function(){{
      var bruto=($("emoji-codigo-manual").value||"").trim();
      var m=bruto.match(/<a?:[A-Za-z0-9_]{{2,32}}:\\d{{5,25}}>/);
      if(!m){{mostrarToast("Código inválido. Cola um código tipo <a:nome:123456789012345678>.",true);return;}}
      var nome=(m[0].match(/<a?:([A-Za-z0-9_]+):/)||[])[1]||"emoji";
      var id=(m[0].match(/:(\\d+)>/)||[])[1]||"";
      enviarPedidoEmoji(this,{{tipo:"codigo",item_id:id,nome:nome,codigo:m[0]}});
    }});
    function enviarPedidoEmoji(b,extra){{
      var canal=($("f-emoji-canal").value||"").trim()||"comandos-bot";
      var pedidoId=Date.now().toString(36)+Math.random().toString(36).slice(2,10);
      b.disabled=true; var rotulo=b.textContent; b.textContent="Pedindo…";
      var acao=extra.acao||"canal";
      var corpo={{acao:acao,tipo:extra.tipo,item_id:extra.item_id,nome:extra.nome,
        canal:canal,pedido_id:pedidoId}};
      if(extra.url) corpo.url=extra.url;
      if(extra.codigo) corpo.codigo=extra.codigo;
      fetch("/api/emojis/enviar",{{method:"POST",credentials:"same-origin",
        headers:{{"Content-Type":"application/json"}},
        body:JSON.stringify(corpo)}})
        .then(function(r){{return r.json().then(function(d){{return {{ok:r.ok,d:d}}}})}})
        .then(function(res){{
          if(!res.ok || !res.d.ok) throw new Error((res.d&&res.d.erro)||"Não consegui pedir.");
          mostrarToast(acao==="status"
            ? "Pedido! Ela coloca no status em poucos segundos 🖤"
            : acao==="bio"
            ? "Pedido! Ela coloca na bio em poucos segundos 🖤"
            : "Pedido! Ela manda em poucos segundos 🖤");
          var tentativas=0;
          var timer=setInterval(function(){{
            tentativas++;
            atualizarEmojis().then(function(){{
              var c=EMOJIS_ESTADO.confirmacao||{{}};
              if(c.id===res.d.id){{
                clearInterval(timer);
                mostrarToast(c.mensagem||(c.ok?"Pronto! 🖤":"Não deu pra fazer."), !c.ok);
              }}else if(tentativas>=15) clearInterval(timer);
            }});
          }},2000);
        }})
        .catch(function(erro){{mostrarToast(erro.message||"Não consegui falar com o site.",true)}})
        .then(function(){{b.disabled=false;b.textContent=rotulo}});
    }}
    if($("aba-emojis")) $("aba-emojis").addEventListener("click",function(e){{
      var b=e.target.closest("button[data-acao-emoji]"); if(!b) return;
      if(b.dataset.acaoEmoji==="copiar"){{copiarTexto(b.dataset.codigo); return;}}
      enviarPedidoEmoji(b,{{acao:b.dataset.acaoEmoji==="enviar"?"canal":b.dataset.acaoEmoji,
        tipo:b.dataset.tipo,item_id:b.dataset.id,
        nome:b.dataset.nome,url:b.dataset.url||"",
        codigo:b.dataset.codigo||""}});
    }});
    renderEmojis();
    aplicarIdiomaSite();
    if($("f-idioma-site")) $("f-idioma-site").addEventListener("change",function(){{aplicarIdiomaSite();atualizar();}});
    // Rascunho local: o celular pode matar a aba em segundo plano e
    // recarregar a pagina. Guarda o que ele digitou e restaura ao voltar.
    var RASCUNHO_KEY="clair-rascunho-v1", rascunhoTimer=null;
    function camposRascunho(){{
      return Array.prototype.slice.call(
        document.querySelectorAll("#form input, #form textarea, #form select"))
        .filter(function(el){{return el.name && el.type!=="file" && el.type!=="password" && (el.type!=="hidden" || el.id==="f-bio" || el.id==="f-atividade" || el.id==="f-emoji-status")}});
    }}
    function salvarRascunho(){{
      try{{
        var dados={{aba:$("f-aba").value, campos:{{}}}};
        camposRascunho().forEach(function(el){{
          dados.campos[el.name]=(el.type==="checkbox")?el.checked:el.value;
        }});
        localStorage.setItem(RASCUNHO_KEY, JSON.stringify(dados));
      }}catch(e){{}}
    }}
    function agendarRascunho(){{
      if(rascunhoTimer) clearTimeout(rascunhoTimer);
      rascunhoTimer=setTimeout(salvarRascunho, 400);
    }}
    function limparRascunho(){{try{{localStorage.removeItem(RASCUNHO_KEY)}}catch(e){{}}}}
    (function restaurarRascunho(){{
      var bruto=null;
      try{{bruto=localStorage.getItem(RASCUNHO_KEY)}}catch(e){{}}
      if(!bruto) return;
      var dados=null; try{{dados=JSON.parse(bruto)}}catch(e){{}}
      if(!dados || !dados.campos) return;
      var mudou=false;
      camposRascunho().forEach(function(el){{
        if(!(el.name in dados.campos)) return;
        var v=dados.campos[el.name];
        if(el.type==="checkbox"){{if(el.checked!==!!v){{el.checked=!!v;mudou=true}}}}
        else if(el.value!==v){{el.value=v;mudou=true}}
      }});
      if(dados.aba && $("aba-"+dados.aba)){{
        document.querySelectorAll("#tabs button").forEach(function(x){{
          x.classList.toggle("ativa", x.dataset.aba===dados.aba);
        }});
        document.querySelectorAll("section.card").forEach(function(x){{x.classList.remove("visivel")}});
        $("aba-"+dados.aba).classList.add("visivel");
        $("f-aba").value=dados.aba;
      }}
      if(mudou) $("rascunho-aviso").style.display="block";
      aplicarIdiomaSite();
    }})();
    document.querySelectorAll("#form input, #form textarea, #form select").forEach(function(el){{
      el.addEventListener("input",agendarRascunho);
      el.addEventListener("change",agendarRascunho);
    }});
    document.addEventListener("visibilitychange",function(){{
      if(document.hidden) salvarRascunho();
    }});
    window.addEventListener("pagehide",salvarRascunho);
    // Enter em campo de uma linha NUNCA salva nem envia teste sozinho:
    // nas buscas ele só busca; nos outros campos só fecha o teclado
    // (tira o foco). Textarea mantém a quebra de linha normal e botão
    // apertado de propósito continua funcionando.
    document.querySelectorAll("#form input").forEach(function(el){{
      if(["text","password","search","number","tel","url","email"].indexOf(el.type)>=0
         && !el.getAttribute("enterkeyhint")) el.setAttribute("enterkeyhint","done");
    }});
    $("form").addEventListener("keydown",function(e){{
      if(e.key!=="Enter" || e.isComposing) return;
      var el=e.target;
      if(!el || el.tagName==="TEXTAREA" || el.tagName==="BUTTON") return;
      if(el.tagName!=="INPUT" && el.tagName!=="SELECT") return;
      e.preventDefault();
      if(el.id==="emoji-busca") renderEmojis();
      else if(el.id==="emoji-publico-busca") buscarPublicos();
      else if(el.id==="emoji-status-busca") buscarStatusPublicos();
      el.blur();
    }});
    var toast=$("toast");
    if(toast && toast.textContent) setTimeout(function(){{toast.style.display="none"}},5000);
    if(typeof iniciarEditoresVisuais==="function") iniciarEditoresVisuais();
    atualizar();
    var posSalva=parseInt($("f-pos").value||"0",10);
    if(posSalva>0) setTimeout(function(){{window.scrollTo(0,posSalva)}},30);
    </script>"""
    return page("Clair — settings" if idioma_site == "en" else "Clair — configuração", body, idioma_site)


# ---------- parsing de formulário ----------
def parse_multipart(body, content_type):
    """Parser multipart/form-data simples. Retorna (fields, files)."""
    fields, files = {}, {}
    if "boundary=" not in content_type:
        return fields, files
    boundary = content_type.split("boundary=", 1)[1].strip().strip('"').encode()
    parts = body.split(b"--" + boundary)
    for part in parts:
        if not part or part in (b"--\r\n", b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if part.endswith(b"--"):
            part = part[:-2].rstrip(b"\r\n")
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        headers = head.decode("utf-8", "replace")
        name = filename = mime = None
        for line in headers.split("\r\n"):
            low = line.lower()
            if low.startswith("content-disposition:"):
                for piece in line.split(";"):
                    piece = piece.strip()
                    if piece.startswith("name="):
                        name = piece[5:].strip('"')
                    elif piece.startswith("filename="):
                        filename = piece[9:].strip('"')
            elif low.startswith("content-type:"):
                mime = line.split(":", 1)[1].strip()
        if not name:
            continue
        if filename:
            files[name] = (filename, mime or "application/octet-stream", data)
        elif filename == "":
            files[name] = ("", mime or "", b"")
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    server_version = "ClairSite/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # logs curtos
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)

    # helpers
    def _gzip_if_accepted(self, data):
        if len(data) > 10240 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            return gzip.compress(data, 6), True
        return data, False

    def send_html(self, content, status=200, extra_headers=None):
        data, gz = self._gzip_if_accepted(content.encode("utf-8"))
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200):
        data, gz = self._gzip_if_accepted(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, extra_headers=None):
        self.send_response(303)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def logged_in(self):
        cookie = self.headers.get("Cookie", "")
        for piece in cookie.split(";"):
            piece = piece.strip()
            if piece.startswith("clair_session="):
                return valid_session(piece[len("clair_session="):])
        return False

    def drain_body(self, limit=32 * 1024 * 1024):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        remaining = min(length, limit)
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
        if length > limit:
            self.close_connection = True

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            self.drain_body()
            return None
        return self.rfile.read(length) if length else b""

    # rotas
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/config":
            token = self.headers.get("X-Clair-Token", "")
            if not CLAIR_TOKEN or not hmac.compare_digest(token, CLAIR_TOKEN):
                return self.send_json({"erro": "token inválido"}, 401)
            return self.send_json(load_config())
        if path == "/api/emojis":
            if not self.logged_in():
                return self.send_json({"erro": "sessão vencida"}, 401)
            return self.send_json(load_emojis_state())
        if path == "/api/perfil-atual":
            if not self.logged_in():
                return self.send_json({"erro": "sessão vencida"}, 401)
            return self.send_json(load_perfil_atual())
        if path == "/api/servidores":
            if not self.logged_in():
                return self.send_json({"erro": "sessão vencida"}, 401)
            return self.send_json(load_servidores())
        if path == "/api/emojis/publicos":
            if not self.logged_in():
                return self.send_json(
                    {"ok": False, "erro": "Sessão vencida. Recarrega a página e entra de novo."}, 401)
            termo = (parse_qs(urlparse(self.path).query).get("q") or [""])[0]
            if not termo.strip():
                return self.send_json(
                    {"ok": False, "erro": "Escreve um nome pra buscar."}, 400)
            try:
                itens, total = buscar_emojis_publicos(termo)
            except Exception:
                return self.send_json(
                    {"ok": False, "erro": "O emoji.gg não respondeu agora. Tenta de novo daqui a pouco — os emojis dos seus servidores continuam aqui em cima."}, 502)
            return self.send_json({"ok": True, "itens": itens, "total": total})
        if path.startswith("/img/"):
            if not self.logged_in():
                return self.send_json({"erro": "sessão vencida"}, 401)
            cfg = load_config()
            qual = path[len("/img/"):]
            fontes = {
                "foto": (cfg["perfil"].get("foto_base64"), cfg["perfil"].get("foto_mime")),
                "banner": (cfg["perfil"].get("banner_base64"), cfg["perfil"].get("banner_mime")),
                "cartao": ((cfg.get("bem_vindos") or {}).get("cartao_fundo_base64"),
                           (cfg.get("bem_vindos") or {}).get("cartao_fundo_mime")),
            }
            b64, mime = fontes.get(qual, ("", ""))
            if not b64:
                return self.send_json({"erro": "sem imagem"}, 404)
            try:
                data = base64.b64decode(b64)
            except Exception:
                return self.send_json({"erro": "imagem inválida"}, 500)
            etag = '"' + hashlib.sha256(data).hexdigest()[:24] + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", mime or "image/png")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.send_header("ETag", etag)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/sair":
            return self.redirect("/", {"Set-Cookie": "clair_session=; Path=/; Max-Age=0; HttpOnly"})
        if path == "/":
            if not SITE_PASSWORD:
                return self.send_html(page("Clair", '<div class="msg err">O site ainda não tem senha configurada (variável SITE_PASSWORD).</div>'), 503)
            cfg_atual = load_config()
            if not self.logged_in():
                return self.send_html(login_page(idioma=cfg_atual.get("idioma_site")))
            query = parse_qs(urlparse(self.path).query)
            en_site = normalizar_idioma(cfg_atual.get("idioma_site")) == "en"
            if "teste" in query:
                msg = ("Test requested! She'll send it in a few seconds 🖤" if en_site
                       else "Teste pedido! Ela manda em poucos segundos 🖤")
            elif "salvo" in query:
                msg = ("Saved! She'll pick it up in a few seconds 🖤" if en_site
                       else "Salvo! Ela pega em poucos segundos 🖤")
            else:
                msg = ""
            return self.send_html(dashboard_page(cfg_atual, msg=msg, aba=(query.get("aba") or ["perfil"])[0], pos=(query.get("pos") or ["0"])[0]))
        return self.send_html(page("404", '<div class="msg err">Página não encontrada.</div>'), 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/config/restore":
            # A Clair guarda uma cópia da config fora do Render (o disco daqui
            # apaga em deploy/restart) e devolve quando o site resetar.
            token = self.headers.get("X-Clair-Token", "")
            if not CLAIR_TOKEN or not hmac.compare_digest(token, CLAIR_TOKEN):
                return self.send_json({"erro": "token inválido"}, 401)
            length = int(self.headers.get("Content-Length") or 0)
            if length > 16 * 1024 * 1024:
                return self.send_json({"erro": "grande demais"}, 413)
            body = self.rfile.read(length) if length else b""
            try:
                nova = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"erro": "json inválido"}, 400)
            if not isinstance(nova, dict) or not nova.get("atualizado_em"):
                return self.send_json({"erro": "config inválida"}, 400)
            atual = load_config()
            if (atual.get("atualizado_em") or "") >= nova["atualizado_em"]:
                return self.send_json({"ok": True, "restaurado": False})
            cfg = json.loads(json.dumps(DEFAULT_CONFIG))
            for section, values in nova.items():
                if isinstance(values, dict) and isinstance(cfg.get(section), dict):
                    cfg[section].update(values)
                else:
                    cfg[section] = values
            save_config(cfg, preservar_data=True)
            return self.send_json({"ok": True, "restaurado": True})
        if path == "/api/perfil-atual":
            # A Clair publica o perfil real dela no Discord (só
            # leitura) pra prévia do site ficar sempre igual ao que
            # está lá. Guardado separado da config editável.
            token = self.headers.get("X-Clair-Token", "")
            if not CLAIR_TOKEN or not hmac.compare_digest(token, CLAIR_TOKEN):
                self.drain_body()
                return self.send_json({"erro": "token inválido"}, 401)
            body = self.read_body()
            if body is None:
                return self.send_json({"erro": "grande demais"}, 413)
            try:
                dados = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"erro": "json inválido"}, 400)
            limpo = _limpar_perfil_atual(dados)
            if limpo is None:
                return self.send_json({"erro": "json inválido"}, 400)
            import datetime as _dt
            limpo["atualizado_em"] = _dt.datetime.now(
                _dt.timezone.utc).isoformat()
            save_perfil_atual(limpo)
            return self.send_json({"ok": True})
        if path == "/api/servidores":
            # A Clair publica os servidores onde ela está (só leitura).
            token = self.headers.get("X-Clair-Token", "")
            if not CLAIR_TOKEN or not hmac.compare_digest(token, CLAIR_TOKEN):
                self.drain_body()
                return self.send_json({"erro": "token inválido"}, 401)
            body = self.read_body()
            if body is None:
                return self.send_json({"erro": "grande demais"}, 413)
            try:
                dados = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"erro": "json inválido"}, 400)
            limpo = _limpar_servidores(dados)
            if limpo is None:
                return self.send_json({"erro": "json inválido"}, 400)
            import datetime as _dt
            limpo["atualizado_em"] = _dt.datetime.now(
                _dt.timezone.utc).isoformat()
            save_servidores(limpo)
            return self.send_json({"ok": True,
                                   "servidores": len(limpo["servidores"])})
        if path in ("/api/emojis/catalogo", "/api/emojis/confirmacao"):
            # A Clair publica o que pode mandar e confirma cada envio.
            token = self.headers.get("X-Clair-Token", "")
            if not CLAIR_TOKEN or not hmac.compare_digest(token, CLAIR_TOKEN):
                self.drain_body()
                return self.send_json({"erro": "token inválido"}, 401)
            body = self.read_body()
            if body is None:
                return self.send_json({"erro": "grande demais"}, 413)
            try:
                dados = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"erro": "json inválido"}, 400)
            if not isinstance(dados, dict):
                return self.send_json({"erro": "json inválido"}, 400)
            state = load_emojis_state()
            if path == "/api/emojis/catalogo":
                for chave in ("emojis", "figurinhas"):
                    itens = []
                    for item in (dados.get(chave) or [])[:1000]:
                        limpo = _limpar_item_catalogo(item)
                        if limpo:
                            itens.append(limpo)
                    state[chave] = itens
                import datetime as _dt
                state["atualizado_em"] = _dt.datetime.now(
                    _dt.timezone.utc).isoformat()
            else:
                state["confirmacao"] = {
                    "id": dados.get("id"),
                    "ok": bool(dados.get("ok")),
                    "mensagem": str(dados.get("mensagem") or "")[:300],
                }
            save_emojis_state(state)
            return self.send_json({"ok": True})
        if path == "/api/emojis/enviar":
            # Dono pede pra Clair mandar um emoji/figurinha num canal,
            # usar um emoji no status ou colocar na bio. O pedido vai
            # pela config, que ela lê a cada 5 segundos e confirma aqui.
            if not self.logged_in():
                self.drain_body()
                return self.send_json(
                    {"ok": False, "erro": "Sessão vencida. Recarrega a página e entra de novo."}, 401)
            body = self.read_body()
            if body is None:
                return self.send_json({"ok": False, "erro": "Pedido grande demais."}, 413)
            try:
                dados = json.loads(body.decode("utf-8"))
            except Exception:
                return self.send_json({"ok": False, "erro": "Pedido inválido."}, 400)
            acao = str(dados.get("acao") or "canal")
            tipo = str(dados.get("tipo") or "")
            item_id = str(dados.get("item_id") or "")
            nome = str(dados.get("nome") or "")[:64]
            url_publica = str(dados.get("url") or "")
            codigo = str(dados.get("codigo") or "").strip()
            if acao not in ("canal", "status", "bio") \
                    or tipo not in ("emoji", "figurinha", "publico", "codigo") \
                    or not item_id.isdigit():
                return self.send_json({"ok": False, "erro": "Item inválido."}, 400)
            if tipo == "figurinha" and acao != "canal":
                return self.send_json(
                    {"ok": False, "erro": "Figurinha não vai no status nem na bio, só em canal."}, 400)
            if tipo == "publico" and not re.fullmatch(
                    r"https://cdn3\.emoji\.gg/emojis/[A-Za-z0-9_.-]+", url_publica):
                return self.send_json(
                    {"ok": False, "erro": "Imagem pública inválida."}, 400)
            if tipo in ("emoji", "codigo"):
                m_codigo = re.fullmatch(
                    r"<a?:[A-Za-z0-9_]{2,32}:(\d{5,25})>", codigo)
                if not m_codigo or m_codigo.group(1) != item_id:
                    return self.send_json(
                        {"ok": False, "erro": "Código inválido. Cola um código tipo <a:nome:123456789012345678>."}, 400)
            cfg = load_config()
            emojis_cfg = cfg.get("emojis") or {}
            anterior = emojis_cfg.get("pedido") or {}
            pedido_id = str(dados.get("pedido_id") or "")[:40]
            if pedido_id and pedido_id == anterior.get("pedido_id"):
                # Retry do navegador: o pedido já entrou, não duplica
                # (nem vira erro de "já está na bio").
                return self.send_json({"ok": True, "id": anterior.get("id")})
            perfil = cfg.get("perfil") or {}
            cfg["perfil"] = perfil
            if acao == "bio":
                # Código conhecido (catálogo/código colado): confere aqui
                # se cabe. Público: estima o tamanho do código que ela
                # vai gerar ao importar (nome_id) e recusa se nem assim
                # couber; a conferência exata é dela, antes de aplicar.
                bio_atual = str(perfil.get("bio") or "").strip()
                if codigo and codigo in bio_atual:
                    return self.send_json(
                        {"ok": False, "erro": "Esse emoji já está na bio dela."}, 400)
                if codigo:
                    precisa = len(codigo) + (1 if bio_atual else 0)
                elif bio_atual:
                    base = re.sub(r"[^a-zA-Z0-9_]+", "_",
                                  nome.replace(" ", "_")).strip("_")[:32] or "emoji"
                    sufixo = "_" + item_id
                    nome_importado = (base[:32 - len(sufixo)] + sufixo).strip("_")
                    precisa = len(nome_importado) + 24 + 1
                else:
                    precisa = 0
                if bio_atual and len(bio_atual) + precisa > BIO_MAX:
                    return self.send_json(
                        {"ok": False, "erro": (
                            f"Não cabe na bio: ela já tem {len(bio_atual)} de "
                            f"{BIO_MAX} caracteres e esse emoji precisa de "
                            f"mais {precisa}. Apaga um pedaço da bio na aba "
                            "Perfil, salva, e tenta de novo.")}, 400)
                if codigo:
                    perfil["bio"] = (bio_atual + " " + codigo).strip()
            elif acao == "status" and codigo:
                perfil["emoji_status"] = codigo
            try:
                novo_id = int(anterior.get("id") or 0) + 1
            except (TypeError, ValueError):
                novo_id = 1
            import datetime as _dt
            canal = (str(dados.get("canal") or "").strip()
                     or emojis_cfg.get("canal") or "comandos-bot")[:100]
            cfg["emojis"] = {
                "canal": canal if acao == "canal"
                         else (emojis_cfg.get("canal") or canal),
                "pedido": {
                    "id": novo_id, "acao": acao, "tipo": tipo,
                    "item_id": item_id, "nome": nome,
                    "canal": canal,
                    "url": url_publica if tipo == "publico" else "",
                    "codigo": codigo if tipo in ("emoji", "codigo") else "",
                    "quando": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                    "pedido_id": pedido_id,
                },
            }
            save_config(cfg)
            return self.send_json({"ok": True, "id": novo_id})
        if path == "/login":
            body = self.read_body()
            if body is None:
                return self.send_html(login_page("Pedido grande demais."), 413)
            fields = parse_qs(body.decode("utf-8", "replace"))
            senha = (fields.get("senha") or [""])[0]
            if SITE_PASSWORD and hmac.compare_digest(senha, SITE_PASSWORD):
                cookie = f"clair_session={make_session_cookie()}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                return self.redirect("/", {"Set-Cookie": cookie})
            idioma_login = load_config().get("idioma_site")
            erro_login = ("Wrong password. Try again."
                          if normalizar_idioma(idioma_login) == "en"
                          else "Senha errada. Tenta de novo.")
            return self.send_html(login_page(erro_login, idioma_login), 401)
        if path == "/salvar":
            via_fetch = self.headers.get("X-Clair-Fetch") == "1"
            if not self.logged_in():
                self.drain_body()
                if via_fetch:
                    return self.send_json({"ok": False, "erro": "Sessão vencida. Recarrega a página e entra de novo."}, 401)
                return self.redirect("/")
            body = self.read_body()
            if body is None:
                if via_fetch:
                    return self.send_json({"ok": False, "erro": "Arquivo grande demais. Foto, banner e fundo do cartão: até 2 MB cada."}, 413)
                return self.send_html(dashboard_page(load_config(), erro="Arquivo grande demais. Foto, banner e fundo do cartão: até 2 MB cada."), 413)
            fields, files = parse_multipart(body, self.headers.get("Content-Type", ""))
            cfg = load_config()

            # Transmissão: o Discord só aceita link da Twitch (ou YouTube)
            # pra bolinha roxa. Erro exato aqui, antes de salvar qualquer
            # coisa, em vez de salvar e ela recusar em silêncio depois.
            import re as _re_perfil
            if fields.get("status", "").strip() == "streaming":
                stream_url = fields.get("stream_url", "").strip()
                if not _re_perfil.fullmatch(
                        r"https?://(www\.)?(twitch\.tv|youtube\.com|youtu\.be)/\S+",
                        stream_url):
                    erro_stream = ("Link de transmissão inválido: cola um link "
                                   "da Twitch, tipo https://twitch.tv/seucanal")
                    if via_fetch:
                        return self.send_json({"ok": False, "erro": erro_stream}, 400)
                    return self.send_html(
                        dashboard_page(cfg, erro=erro_stream), 400)
            # Editor da bio/status: :nome: de emoji dos servidores dela
            # já vira código aqui; :nome: público fica na config e a
            # Clair importa/resolve ao aplicar. Limites conferidos com
            # o tamanho final estimado, erro claro antes de salvar.
            def _falhar_editor(mensagem):
                if via_fetch:
                    self.send_json({"ok": False, "erro": mensagem}, 400)
                else:
                    self.send_html(dashboard_page(cfg, erro=mensagem), 400)
            mapa_emojis = _mapa_catalogo_emojis()
            bio_editor = _resolver_placeholders_catalogo(
                fields.get("bio", "").strip(), mapa_emojis)
            if _estimar_tamanho_bio(bio_editor) > BIO_MAX:
                _falhar_editor(
                    f"Bio passou do limite: fica com cerca de "
                    f"{_estimar_tamanho_bio(bio_editor)} de {BIO_MAX} "
                    "caracteres (emoji personalizado conta o código "
                    "inteiro). Apaga um pedaço e salva de novo.")
                return
            atividade_editor = fields.get("atividade", "").strip()
            emoji_status = fields.get("emoji_status", "").strip()
            tokens_emoji = sorted(
                list(_RE_CODIGO_EMOJI.finditer(atividade_editor)) +
                list(_RE_PLACEHOLDER_EMOJI.finditer(atividade_editor)),
                key=lambda m: m.start())
            if len(tokens_emoji) > 1:
                _falhar_editor(
                    "No status só cabe 1 emoji personalizado (o que "
                    "aparece do lado do texto). Deixa só um :nome: no "
                    "texto de atividade; os outros podem ir na bio.")
                return
            if tokens_emoji:
                token = tokens_emoji[0]
                bruto = token.group(0)
                if bruto.startswith(":"):
                    emoji_status = mapa_emojis.get(
                        _norm_nome_emoji(bruto.strip(":")), bruto)
                else:
                    emoji_status = bruto
                atividade_editor = " ".join((
                    atividade_editor[:token.start()] + " " +
                    atividade_editor[token.end():]).split())
            if len(atividade_editor) > 128:
                _falhar_editor(
                    f"Texto de atividade passou do limite: "
                    f"{len(atividade_editor)} de 128 caracteres. "
                    "Encurta um pouco e salva de novo.")
                return
            m_placeholder = _re_perfil.fullmatch(
                r":([A-Za-z0-9_]{2,32}):", emoji_status)
            if m_placeholder:
                emoji_status = mapa_emojis.get(
                    _norm_nome_emoji(m_placeholder.group(1)),
                    emoji_status)
            elif emoji_status.startswith("<") and not _re_perfil.fullmatch(
                    r"<a?:[A-Za-z0-9_]{2,32}:\d+>", emoji_status):
                _falhar_editor(
                    "Emoji do status inválido: digita um emoji comum "
                    "(tipo 😈), um :nome: (tipo :pepe:) ou toca num "
                    "emoji da fileira.")
                return
            elif emoji_status.startswith(":"):
                _falhar_editor(
                    "Emoji do status inválido: usa :nome: com nome de "
                    "emoji, tipo :pepe:, ou um emoji comum.")
                return

            for campo, chave in (("foto", "foto"), ("banner", "banner")):
                filename, mime, data = files.get(campo, ("", "", b""))
                if filename and data:
                    if len(data) > MAX_IMAGE_BYTES:
                        if via_fetch:
                            return self.send_json({"ok": False, "erro": f"A {campo} passou de 2 MB. Escolhe uma menor."}, 413)
                        return self.send_html(
                            dashboard_page(cfg, erro=f"A {campo} passou de 2 MB. Escolhe uma menor."),
                            413,
                        )
                    if not mime.startswith("image/"):
                        if via_fetch:
                            return self.send_json({"ok": False, "erro": f"O arquivo da {campo} não é imagem."}, 400)
                        return self.send_html(
                            dashboard_page(cfg, erro=f"O arquivo da {campo} não é imagem."),
                            400,
                        )
                    cfg["perfil"][chave + "_base64"] = base64.b64encode(data).decode()
                    cfg["perfil"][chave + "_mime"] = mime

            cfg["perfil"]["nome"] = fields.get("nome", "").strip()[:32] or cfg["perfil"]["nome"]
            cfg["perfil"]["nome_exibicao"] = fields.get("nome_exibicao", "").strip()[:32]
            cfg["perfil"]["bio"] = bio_editor
            status = fields.get("status", "dnd")
            cfg["perfil"]["status"] = status if status in dict(STATUS_OPTIONS) else "dnd"
            cfg["perfil"]["atividade"] = atividade_editor
            cfg["perfil"]["emoji_status"] = emoji_status[:100]
            cfg["perfil"]["stream_url"] = fields.get("stream_url", "").strip()[:200]
            cfg["perfil"]["stream_texto"] = fields.get("stream_texto", "").strip()[:128]

            for key, _label, _desc in FUNCOES:
                cfg["funcoes"][key] = ("funcao_" + key) in fields
            if "funcao_moderacao" in fields or "palavras" in fields:
                cfg["funcoes"]["moderacao"] = "funcao_moderacao" in fields
            if "responder_outros_presente" in fields:
                cfg["funcoes"]["responder_outros"] = \
                    "funcao_responder_outros" in fields
                cfg["funcoes"]["so_gabriel"] = False

            if "idioma" in fields:
                cfg["idioma"] = normalizar_idioma(fields.get("idioma"))
            if "idioma_site" in fields:
                cfg["idioma_site"] = normalizar_idioma(fields.get("idioma_site"))

            autorizados = []
            for linha in fields.get("autorizados", "").splitlines():
                linha = linha.strip()
                if not linha:
                    continue
                partes = linha.split(None, 1)
                autorizados.append(
                    {"id": partes[0], "nome": partes[1].strip() if len(partes) > 1 else ""}
                )
            cfg["autorizados"] = autorizados

            # Palavra secreta do dono: guarda só o hash, nunca o texto.
            # Campo vazio mantém a atual; a chavinha apaga (desliga).
            if "palavra_dono_apagar" in fields:
                cfg["palavra_dono_hash"] = ""
            elif fields.get("palavra_dono", "").strip():
                cfg["palavra_dono_hash"] = hash_palavra_dono(fields["palavra_dono"])

            cfg["moderacao"]["palavras_bloqueadas"] = [
                p.strip() for p in fields.get("palavras", "").splitlines() if p.strip()
            ]
            cfg["moderacao"]["apagar_mensagem"] = "mod_apagar" in fields
            cfg["moderacao"]["avisar_gabriel"] = "mod_avisar" in fields
            try:
                mutes = [int(x) for x in fields.get("mutes", "").replace(";", ",").split(",") if x.strip()]
                if mutes:
                    cfg["moderacao"]["mute_minutos"] = [max(1, min(60, x)) for x in mutes[:10]]
            except ValueError:
                pass
            try:
                cfg["moderacao"]["banir_na_vez"] = max(1, min(20, int(fields.get("banir_na_vez", "5"))))
            except ValueError:
                pass

            # AutoMod: só mexe se o formulário trouxe a aba (página
            # antiga em cache não apaga o que já estava salvo).
            if "am_presente" in fields:
                def _am_int(campo, padrao, minimo, maximo):
                    try:
                        return max(minimo, min(maximo, int(round(float(
                            fields.get(campo, "") or padrao)))))
                    except (TypeError, ValueError):
                        return padrao
                def _am_linhas(campo, limite=200):
                    return [x.strip()[:100] for x in
                            fields.get(campo, "").splitlines()
                            if x.strip()][:limite]
                def _am_acao(campo):
                    valor = fields.get(campo, "").strip()
                    return valor if valor in ("apagar", "avisar",
                                               "apagar_avisar") \
                        else "apagar_avisar"
                def _am_check(chave, extras):
                    check = {"ligado": f"am_{chave}_ligado" in fields,
                             "acao": _am_acao(f"am_{chave}_acao")}
                    check.update(extras)
                    return check
                cfg["automod"] = {
                    "palavras": _am_check("palavras", {
                        "lista": _am_linhas("am_palavras_lista", 500)}),
                    "repetido": _am_check("repetido", {
                        "vezes": _am_int("am_repetido_vezes", 3, 2, 20),
                        "segundos": _am_int("am_repetido_segundos", 60, 5, 3600)}),
                    "convites": _am_check("convites", {}),
                    "links": _am_check("links", {
                        "permitidos": _am_linhas("am_links_permitidos")}),
                    "maiusculas": _am_check("maiusculas", {
                        "porcentagem": _am_int("am_maiusculas_porcentagem", 70, 10, 100)}),
                    "excesso": _am_check("excesso", {
                        "emojis": _am_int("am_excesso_emojis", 10, 1, 100),
                        "spoilers": _am_int("am_excesso_spoilers", 5, 1, 50),
                        "mencoes": _am_int("am_excesso_mencoes", 5, 1, 50)}),
                    "zalgo": _am_check("zalgo", {}),
                    "antispam": _am_check("antispam", {
                        "mensagens": _am_int("am_antispam_mensagens", 5, 2, 50),
                        "segundos": _am_int("am_antispam_segundos", 5, 1, 600)}),
                    "escalada": {
                        "silenciar_apos": _am_int("am_escalada_silenciar_apos", 0, 0, 50),
                        "silenciar_minutos": _am_int("am_escalada_silenciar_minutos", 10, 1, 40320),
                        "banir_apos": _am_int("am_escalada_banir_apos", 0, 0, 50)},
                    "canais_isentos": _am_linhas("am_canais_isentos"),
                    "cargos_isentos": _am_linhas("am_cargos_isentos"),
                }

            import datetime as _dt
            import re as _re
            cor = fields.get("bv_cor", "#e11d2e").strip()
            cor_texto = fields.get("bv_cartao_cor_texto", "#ffffff").strip()
            bv_anterior = cfg.get("bem_vindos") or {}
            cartao_fundo_base64 = bv_anterior.get("cartao_fundo_base64", "")
            cartao_fundo_mime = bv_anterior.get("cartao_fundo_mime", "")
            fundo_nome, fundo_mime, fundo_data = files.get("bv_cartao_fundo", ("", "", b""))
            if fundo_nome and fundo_data:
                if len(fundo_data) > MAX_IMAGE_BYTES:
                    if via_fetch:
                        return self.send_json({"ok": False, "erro": "O fundo do cartão passou de 2 MB. Escolhe um menor."}, 413)
                    return self.send_html(
                        dashboard_page(cfg, erro="O fundo do cartão passou de 2 MB. Escolhe um menor."),
                        413,
                    )
                if not fundo_mime.startswith("image/"):
                    if via_fetch:
                        return self.send_json({"ok": False, "erro": "O arquivo do fundo do cartão não é imagem."}, 400)
                    return self.send_html(
                        dashboard_page(cfg, erro="O arquivo do fundo do cartão não é imagem."),
                        400,
                    )
                cartao_fundo_base64 = base64.b64encode(fundo_data).decode()
                cartao_fundo_mime = fundo_mime
            estilo = fields.get("bv_estilo", "embed").strip()
            teste_anterior = bv_anterior.get("teste") or {}
            pedir_teste = fields.get("acao") == "teste"
            pedido_id = fields.get("pedido_id", "").strip()[:40]
            if pedir_teste and pedido_id and pedido_id == teste_anterior.get("pedido_id"):
                # Retry do navegador de um pedido que já chegou: não duplica.
                teste = teste_anterior
            elif pedir_teste:
                try:
                    novo_id = int(teste_anterior.get("id") or 0) + 1
                except (TypeError, ValueError):
                    novo_id = 1
                teste = {
                    "id": novo_id,
                    "canal": (fields.get("bv_teste_canal", "").strip()
                              or fields.get("bv_canal", "").strip())[:100],
                    "quando": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                    "pedido_id": pedido_id,
                }
            else:
                # Salvar normal também guarda o canal de teste digitado,
                # sem pedir teste novo (id continua o mesmo).
                teste = dict(teste_anterior)
                canal_teste = fields.get("bv_teste_canal", "").strip()[:100]
                if canal_teste:
                    teste["canal"] = canal_teste
            # Ajustes do cartão. Página antiga em cache não manda esses
            # campos: nesse caso mantém o que já estava salvo.
            def _ajuste_opcao(campo, chave, opcoes, padrao):
                valor = fields.get(campo, "").strip()
                if valor in opcoes:
                    return valor
                anterior = bv_anterior.get(chave)
                return anterior if anterior in opcoes else padrao
            def _ajuste_numero(campo, chave, padrao, minimo, maximo):
                try:
                    return max(minimo, min(maximo,
                                           int(round(float(fields[campo])))))
                except (KeyError, TypeError, ValueError):
                    try:
                        return max(minimo, min(maximo, int(round(
                            float(bv_anterior.get(chave))))))
                    except (TypeError, ValueError):
                        return padrao
            if "bv_cartao_tamanho" in fields:
                cartao_borda_ligada = "bv_cartao_borda_ligada" in fields
            else:
                anterior_borda = bv_anterior.get("cartao_borda_ligada")
                cartao_borda_ligada = (True if anterior_borda is None
                                       else bool(anterior_borda))
            cor_borda = fields.get("bv_cartao_borda_cor", "").strip()
            if not _re.fullmatch(r"#[0-9a-fA-F]{6}", cor_borda):
                anterior_cor = str(bv_anterior.get("cartao_borda_cor") or "")
                cor_borda = (anterior_cor if _re.fullmatch(
                    r"#[0-9a-fA-F]{6}", anterior_cor) else "#e11d2e")
            cfg["bem_vindos"] = {
                "ligado": "bv_ligado" in fields,
                "canal": fields.get("bv_canal", "").strip()[:100],
                "titulo": fields.get("bv_titulo", "").strip()[:256],
                "mensagem": fields.get("bv_mensagem", "").strip()[:2000],
                "cor": cor if _re.fullmatch(r"#[0-9a-fA-F]{6}", cor) else "#e11d2e",
                "rodape": fields.get("bv_rodape", "").strip()[:256],
                "mostrar_foto": "bv_foto" in fields,
                "estilo": estilo if estilo in ("embed", "imagem", "ambos") else "embed",
                "mensagem_texto": fields.get("bv_mensagem_texto", "").strip()[:2000],
                "cartao_fundo_base64": cartao_fundo_base64,
                "cartao_fundo_mime": cartao_fundo_mime,
                "cartao_texto_cima": fields.get("bv_cartao_texto_cima", "").strip()[:100],
                "cartao_texto_baixo": fields.get("bv_cartao_texto_baixo", "").strip()[:200],
                "cartao_cor_texto": cor_texto if _re.fullmatch(r"#[0-9a-fA-F]{6}", cor_texto) else "#ffffff",
                "cartao_tamanho": _ajuste_opcao(
                    "bv_cartao_tamanho", "cartao_tamanho",
                    ("padrao", "grande", "quadrado", "alto"), "padrao"),
                "cartao_foto_posicao": _ajuste_opcao(
                    "bv_cartao_foto_posicao", "cartao_foto_posicao",
                    ("esquerda", "centro", "direita"), "esquerda"),
                "cartao_foto_tamanho": _ajuste_numero(
                    "bv_cartao_foto_tamanho", "cartao_foto_tamanho",
                    60, 30, 90),
                "cartao_foto_formato": _ajuste_opcao(
                    "bv_cartao_foto_formato", "cartao_foto_formato",
                    ("circulo", "quadrado", "arredondado"), "circulo"),
                "cartao_borda_ligada": cartao_borda_ligada,
                "cartao_borda_cor": cor_borda,
                "cartao_borda_grossura": _ajuste_numero(
                    "bv_cartao_borda_grossura", "cartao_borda_grossura",
                    8, 0, 24),
                "dm_ligado": "bv_dm_ligado" in fields,
                "dm_mensagem": fields.get("bv_dm_mensagem", "").strip()[:2000],
                "teste": teste,
            }

            emojis_anterior = cfg.get("emojis") or {}
            cfg["emojis"] = {
                "canal": (fields.get("emoji_canal", "").strip()
                          or emojis_anterior.get("canal") or "comandos-bot")[:100],
                "pedido": emojis_anterior.get("pedido") or
                          {"id": 0, "tipo": "", "item_id": "", "nome": "",
                           "canal": "", "quando": "", "pedido_id": ""},
            }
            save_config(cfg)
            aba_volta = fields.get("aba_atual", "perfil")
            if aba_volta not in ("perfil", "funcoes", "comandos", "bemvindos", "autorizados", "moderacao", "automod", "servidores") + (("emojis",) if MOSTRAR_EMOJIS_UI else ()):
                aba_volta = "bemvindos" if pedir_teste else "perfil"
            try:
                pos_volta = max(0, min(100000, int(fields.get("posicao") or 0)))
            except ValueError:
                pos_volta = 0
            if via_fetch:
                return self.send_json({
                    "ok": True,
                    "acao": "teste" if pedir_teste else "salvar",
                    "teste_id": teste.get("id") if pedir_teste else None,
                    "mensagem": (
                        ("Test requested! She'll send it in a few seconds 🖤"
                         if pedir_teste else
                         "Saved! She'll pick it up in a few seconds 🖤")
                        if normalizar_idioma(cfg.get("idioma_site")) == "en" else
                        ("Teste pedido! Ela manda em poucos segundos 🖤"
                         if pedir_teste else
                         "Salvo! Ela pega em poucos segundos 🖤")),
                    "versao": VERSAO_SITE,
                    "perfil": {
                        "bio": cfg["perfil"]["bio"],
                        "atividade": cfg["perfil"]["atividade"],
                        "emoji_status": cfg["perfil"]["emoji_status"],
                    },
                })
            return self.redirect(f"/?{'teste' if pedir_teste else 'salvo'}=1&aba={aba_volta}&pos={pos_volta}")
        return self.send_html(page("404", '<div class="msg err">Página não encontrada.</div>'), 404)


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Site da Clair no ar na porta {PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
