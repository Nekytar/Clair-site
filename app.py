#!/usr/bin/env python3
"""Site de configuração da Clair — Python stdlib apenas.

Variáveis de ambiente:
  PORT           porta (Render usa 10000)
  SITE_PASSWORD  senha de login do site
  CLAIR_TOKEN    token que a Clair usa em GET /api/config (header X-Clair-Token)
  SECRET_KEY     chave para assinar o cookie de sessão (opcional)
"""
import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
PORT = int(os.environ.get("PORT", "10000"))
SITE_PASSWORD = os.environ.get("SITE_PASSWORD", "")
CLAIR_TOKEN = os.environ.get("CLAIR_TOKEN", "")
SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB por imagem
MAX_BODY_BYTES = 6 * 1024 * 1024

DEFAULT_CONFIG = {
    "perfil": {
        "nome": "Clair by sxsmi",
        "bio": "",
        "status": "dnd",
        "atividade": "filha de sxsmi 😈",
        "foto_base64": "",
        "foto_mime": "",
        "banner_base64": "",
        "banner_mime": "",
    },
    "funcoes": {
        "ia": True,
        "moderacao": True,
        "voz_call": False,
        "so_gabriel": True,
        "avisos_terceiros": True,
        "aviso_servidor_novo": True,
    },
    "autorizados": [],  # lista de {"id": "...", "nome": "..."}
    "moderacao": {
        "palavras_bloqueadas": [],
        "apagar_mensagem": True,
        "avisar_gabriel": True,
        "mute_minutos": [2, 3, 4, 5],
        "banir_na_vez": 5,
    },
    "bem_vindos": {
        "ligado": False,
        "canal": "",
        "titulo": "Bem-vindo(a), {membro}! 🖤",
        "mensagem": "Você entrou no {servidor}. Agora somos {quantidade} membros. Fica à vontade!",
        "cor": "#e11d2e",
        "rodape": "Clair • boas-vindas",
        "mostrar_foto": True,
        "dm_ligado": False,
        "dm_mensagem": "Oi, {membro}! Bem-vindo(a) ao {servidor} 🖤",
    },
    "atualizado_em": "",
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
    return cfg


def save_config(cfg):
    import datetime

    cfg["atualizado_em"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with _lock:
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)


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
*{box-sizing:border-box}
body{margin:0;background:#0a0a0c;color:#ece7e7;font-family:Georgia,'Times New Roman',serif;
background-image:radial-gradient(ellipse at 50% -10%,#3d0a10 0%,#0a0a0c 55%)}
.wrap{max-width:760px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:2rem;letter-spacing:.35em;text-align:center;margin:28px 0 4px;color:#f5eded;font-weight:normal}
.sub{text-align:center;color:#b08a8a;letter-spacing:.2em;font-size:.8rem;margin-bottom:28px;text-transform:uppercase}
.eyes{text-align:center;font-size:1.6rem;letter-spacing:.6em;color:#e11d2e;text-shadow:0 0 18px #e11d2e}
.card{background:rgba(20,16,18,.92);border:1px solid #3a2328;border-radius:14px;padding:20px;margin:18px 0;
box-shadow:0 8px 30px rgba(0,0,0,.6)}
.card h2{margin:0 0 16px;font-size:1.05rem;letter-spacing:.25em;text-transform:uppercase;color:#e8b4b8;font-weight:normal}
label{display:block;margin:14px 0 6px;color:#cbb9ba;font-size:.92rem}
input[type=text],textarea,select,input[type=color]{width:100%;background:#141013;border:1px solid #402a30;color:#f2eaea;
border-radius:9px;padding:11px 12px;font-size:1rem;font-family:inherit}
textarea{min-height:84px;resize:vertical}
input[type=file]{color:#cbb9ba;font-size:.9rem}
.row{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:11px 0;border-bottom:1px solid #2a1c20}
.row:last-child{border-bottom:none}
.row span{font-size:1rem}
.row small{display:block;color:#9a8285;font-size:.8rem;margin-top:2px}
.switch{position:relative;width:52px;height:28px;flex:none}
.switch input{opacity:0;width:0;height:0}
.slider{position:absolute;inset:0;background:#332227;border-radius:28px;transition:.2s;cursor:pointer}
.slider:before{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;background:#8d7478;border-radius:50%;transition:.2s}
.switch input:checked + .slider{background:#8f1220}
.switch input:checked + .slider:before{transform:translateX(24px);background:#ff3348;box-shadow:0 0 12px #e11d2e}
.btn{display:block;width:100%;background:linear-gradient(180deg,#b31226,#7d0c1a);color:#fff;border:none;
border-radius:11px;padding:15px;font-size:1.05rem;letter-spacing:.2em;text-transform:uppercase;cursor:pointer;font-family:inherit}
.btn:active{transform:scale(.99)}
.msg{border-radius:10px;padding:12px 14px;margin:14px 0;text-align:center}
.ok{background:#12261a;border:1px solid #1f5c36;color:#a9e8c0}
.err{background:#2b0d12;border:1px solid #7d1a28;color:#ffb3ba}
.hint{color:#9a8285;font-size:.82rem;margin-top:6px}
img.preview{max-width:120px;border-radius:50%;border:2px solid #8f1220;display:block;margin-top:8px}
img.preview.banner{max-width:100%;border-radius:10px}
.login{max-width:380px;margin:12vh auto 0}
a{color:#ff8291}
"""

STATUS_OPTIONS = [
    ("online", "🟢 Online"),
    ("idle", "🟡 Ausente"),
    ("dnd", "🔴 Não perturbe"),
    ("invisible", "⚫ Invisível"),
]

FUNCOES = [
    ("ia", "Inteligência artificial", "Ela conversa e responde como gente"),
    ("moderacao", "Moderação", "Apaga xingamento e castiga quem passar do limite"),
    ("voz_call", "Voz na call", "Ela fala por voz dentro da call"),
    ("so_gabriel", "Responder só ao Gabriel", "Ignora todo mundo, menos você e os autorizados"),
    ("avisos_terceiros", "Avisos de terceiros", "Te avisa no privado quando alguém tenta falar com ela"),
    ("aviso_servidor_novo", "Aviso de servidor novo", "Te avisa quando colocarem ela em um servidor"),
]


def page(title, body):
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><div class="wrap">{body}</div></body></html>"""


def login_page(erro=""):
    msg = f'<div class="msg err">{html.escape(erro)}</div>' if erro else ""
    body = f"""
    <div class="login">
      <div class="eyes">● ●</div>
      <h1>CLAIR</h1>
      <div class="sub">painel da filha de sxsmi</div>
      {msg}
      <form method="post" action="/login" class="card">
        <label for="senha">Senha</label>
        <input type="text" id="senha" name="senha" autocomplete="current-password"
               style="-webkit-text-security:disc" required autofocus>
        <div style="height:16px"></div>
        <button class="btn" type="submit">Entrar</button>
      </form>
    </div>"""
    return page("Clair — entrar", body)


def esc(v):
    return html.escape(str(v), quote=True)


def dashboard_page(cfg, msg="", erro=""):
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
    foto_prev = ""
    if p.get("foto_base64"):
        foto_prev = f'<img class="preview" src="data:{esc(p.get("foto_mime") or "image/png")};base64,{p["foto_base64"]}" alt="foto atual">'
    banner_prev = ""
    if p.get("banner_base64"):
        banner_prev = f'<img class="preview banner" src="data:{esc(p.get("banner_mime") or "image/png")};base64,{p["banner_base64"]}" alt="banner atual">'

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

    body = f"""
    <div class="eyes">● ●</div>
    <h1>CLAIR</h1>
    <div class="sub">configuração dela, do seu jeito</div>
    {notice}
    <form method="post" action="/salvar" enctype="multipart/form-data">

      <section class="card"><h2>Perfil</h2>
        <label>Nome dela</label>
        <input type="text" name="nome" maxlength="32" value="{esc(p.get('nome',''))}">
        <label>Foto de perfil</label>
        <input type="file" name="foto" accept="image/*">
        {foto_prev}
        <div class="hint">Até 2 MB. Deixe vazio para manter a foto atual.</div>
        <label>Banner</label>
        <input type="file" name="banner" accept="image/*">
        {banner_prev}
        <div class="hint">Até 2 MB. Deixe vazio para manter o banner atual.</div>
        <label>Bio</label>
        <textarea name="bio" maxlength="190">{esc(p.get('bio',''))}</textarea>
        <label>Status</label>
        <select name="status">{status_opts}</select>
        <label>Texto de atividade</label>
        <input type="text" name="atividade" maxlength="128" value="{esc(p.get('atividade',''))}">
      </section>

      <section class="card"><h2>Funções</h2>{funcoes_html}</section>

      <section class="card"><h2>Quem pode falar com ela</h2>
        <label>Uma pessoa por linha: ID do Discord e, se quiser, o nome</label>
        <textarea name="autorizados" placeholder="123456789012345678 Maria">{esc(autorizados_txt)}</textarea>
        <div class="hint">Você, Gabriel, sempre pode. Aqui vão só as outras pessoas.</div>
      </section>

      <section class="card"><h2>Moderação</h2>
        <label>Palavras bloqueadas (uma por linha)</label>
        <textarea name="palavras">{esc(palavras_txt)}</textarea>
        <div class="row"><span>Apagar a mensagem<small>Some na hora do canal</small></span>
          <label class="switch"><input type="checkbox" name="mod_apagar"{" checked" if m.get('apagar_mensagem') else ""}>
          <span class="slider"></span></label></div>
        <div class="row"><span>Te avisar no privado<small>Quem foi, onde e quantas vezes</small></span>
          <label class="switch"><input type="checkbox" name="mod_avisar"{" checked" if m.get('avisar_gabriel') else ""}>
          <span class="slider"></span></label></div>
        <label>Castigo de silêncio, em minutos (1ª, 2ª, 3ª, 4ª vez)</label>
        <input type="text" name="mutes" value="{esc(mutes_txt)}">
        <label>Banir na vez número</label>
        <input type="text" name="banir_na_vez" inputmode="numeric" value="{esc(m.get('banir_na_vez',5))}">
      </section>

      <section class="card"><h2>Bem-vindos</h2>
        <div class="row"><span>Boas-vindas ligadas<small>Quando alguém novo entrar no servidor</small></span>
          <label class="switch"><input type="checkbox" name="bv_ligado"{" checked" if bv.get('ligado') else ""}>
          <span class="slider"></span></label></div>
        <label>Canal de boas-vindas (ID ou nome do canal)</label>
        <input type="text" name="bv_canal" value="{esc(bv.get('canal',''))}" placeholder="ex.: bem-vindos">
        <label>Título do embed</label>
        <input type="text" name="bv_titulo" maxlength="256" value="{esc(bv.get('titulo',''))}">
        <label>Mensagem do embed</label>
        <textarea name="bv_mensagem" maxlength="2000">{esc(bv.get('mensagem',''))}</textarea>
        <div class="hint">Variáveis: {{membro}} marca a pessoa, {{servidor}} nome do servidor, {{quantidade}} total de membros.</div>
        <label>Cor do embed</label>
        <input type="color" name="bv_cor" value="{esc(bv.get('cor','#e11d2e'))}" style="height:48px;padding:4px">
        <label>Texto do rodapé</label>
        <input type="text" name="bv_rodape" maxlength="256" value="{esc(bv.get('rodape',''))}">
        <div class="row"><span>Mostrar foto do membro<small>Foto de perfil dele dentro do embed</small></span>
          <label class="switch"><input type="checkbox" name="bv_foto"{" checked" if bv.get('mostrar_foto') else ""}>
          <span class="slider"></span></label></div>
        <div class="row"><span>Mensagem no privado<small>Ela manda boas-vindas no privado do membro novo</small></span>
          <label class="switch"><input type="checkbox" name="bv_dm_ligado"{" checked" if bv.get('dm_ligado') else ""}>
          <span class="slider"></span></label></div>
        <label>Texto da mensagem no privado</label>
        <textarea name="bv_dm_mensagem" maxlength="2000">{esc(bv.get('dm_mensagem',''))}</textarea>
        <div class="hint">Valem as mesmas variáveis: {{membro}}, {{servidor}}, {{quantidade}}.</div>
      </section>

      <button class="btn" type="submit">Salvar</button>
      <div class="hint" style="text-align:center;margin-top:12px">
        Depois de salvar, ela pega as mudanças sozinha em poucos minutos.
        <br><a href="/sair">Sair</a></div>
    </form>"""
    return page("Clair — configuração", body)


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

    def log_message(self, fmt, *args):  # logs curtos
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)

    # helpers
    def send_html(self, content, status=200, extra_headers=None):
        data = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, extra_headers=None):
        self.send_response(303)
        self.send_header("Location", to)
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

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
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
        if path == "/sair":
            return self.redirect("/", {"Set-Cookie": "clair_session=; Path=/; Max-Age=0; HttpOnly"})
        if path == "/":
            if not SITE_PASSWORD:
                return self.send_html(page("Clair", '<div class="msg err">O site ainda não tem senha configurada (variável SITE_PASSWORD).</div>'), 503)
            if not self.logged_in():
                return self.send_html(login_page())
            query = parse_qs(urlparse(self.path).query)
            msg = "Salvo! Ela pega as mudanças em poucos minutos. 🖤" if "salvo" in query else ""
            return self.send_html(dashboard_page(load_config(), msg=msg))
        return self.send_html(page("404", '<div class="msg err">Página não encontrada.</div>'), 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/login":
            body = self.read_body()
            if body is None:
                return self.send_html(login_page("Pedido grande demais."), 413)
            fields = parse_qs(body.decode("utf-8", "replace"))
            senha = (fields.get("senha") or [""])[0]
            if SITE_PASSWORD and hmac.compare_digest(senha, SITE_PASSWORD):
                cookie = f"clair_session={make_session_cookie()}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                return self.redirect("/", {"Set-Cookie": cookie})
            return self.send_html(login_page("Senha errada. Tenta de novo."), 401)
        if path == "/salvar":
            if not self.logged_in():
                return self.redirect("/")
            body = self.read_body()
            if body is None:
                return self.send_html(dashboard_page(load_config(), erro="Arquivo grande demais. Foto e banner: até 2 MB cada."), 413)
            fields, files = parse_multipart(body, self.headers.get("Content-Type", ""))
            cfg = load_config()

            for campo, chave in (("foto", "foto"), ("banner", "banner")):
                filename, mime, data = files.get(campo, ("", "", b""))
                if filename and data:
                    if len(data) > MAX_IMAGE_BYTES:
                        return self.send_html(
                            dashboard_page(cfg, erro=f"A {campo} passou de 2 MB. Escolhe uma menor."),
                            413,
                        )
                    if not mime.startswith("image/"):
                        return self.send_html(
                            dashboard_page(cfg, erro=f"O arquivo da {campo} não é imagem."),
                            400,
                        )
                    cfg["perfil"][chave + "_base64"] = base64.b64encode(data).decode()
                    cfg["perfil"][chave + "_mime"] = mime

            cfg["perfil"]["nome"] = fields.get("nome", "").strip()[:32] or cfg["perfil"]["nome"]
            cfg["perfil"]["bio"] = fields.get("bio", "").strip()[:190]
            status = fields.get("status", "dnd")
            cfg["perfil"]["status"] = status if status in dict(STATUS_OPTIONS) else "dnd"
            cfg["perfil"]["atividade"] = fields.get("atividade", "").strip()[:128]

            for key, _label, _desc in FUNCOES:
                cfg["funcoes"][key] = ("funcao_" + key) in fields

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

            import re as _re
            cor = fields.get("bv_cor", "#e11d2e").strip()
            cfg["bem_vindos"] = {
                "ligado": "bv_ligado" in fields,
                "canal": fields.get("bv_canal", "").strip()[:100],
                "titulo": fields.get("bv_titulo", "").strip()[:256],
                "mensagem": fields.get("bv_mensagem", "").strip()[:2000],
                "cor": cor if _re.fullmatch(r"#[0-9a-fA-F]{6}", cor) else "#e11d2e",
                "rodape": fields.get("bv_rodape", "").strip()[:256],
                "mostrar_foto": "bv_foto" in fields,
                "dm_ligado": "bv_dm_ligado" in fields,
                "dm_mensagem": fields.get("bv_dm_mensagem", "").strip()[:2000],
            }

            save_config(cfg)
            return self.redirect("/?salvo=1")
        return self.send_html(page("404", '<div class="msg err">Página não encontrada.</div>'), 404)


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Site da Clair no ar na porta {PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
