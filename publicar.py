#!/usr/bin/env python3
"""Publica no Instagram os posts de posts.json que chegaram na hora.

So biblioteca padrao. O token vem da variavel de ambiente IG_ACCESS_TOKEN
(no GitHub Actions, do segredo de mesmo nome) e vai sempre no cabecalho
Authorization: Bearer, nunca na URL nem no log.

Regras:
- publica so o post cujo horario ja passou e que ainda nao esta em publicados.json;
- nunca publica o mesmo post duas vezes (publicados.json + conferencia da legenda
  nos ultimos posts da conta, para o caso de o registro nao ter sido salvo);
- nao publica nada com mais de 6 horas de atraso (avisa no log);
- --simular: faz tudo menos criar conteiner e publicar;
- --testar-conteiner ID: cria o(s) conteiner(es) do post e espera FINISHED,
  SEM publicar (o conteiner nao publicado expira sozinho em 24 h).

Tipos: IMAGE, CAROUSEL, REELS e STORY. Story nao tem legenda:
  {"id": "story-2027-01-05-manha", "quando": "2027-01-05T09:00:00-03:00",
   "tipo": "STORY", "arquivos": ["midia/stories/2027-01-05-manha.png"]}

Uso:
  python3 publicar.py                 # rodada normal (o que o workflow chama)
  python3 publicar.py --simular       # mostra o que faria agora
  python3 publicar.py --simular --agora 2026-12-16T19:05:00-03:00
  python3 publicar.py --testar-conteiner post3
"""
import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
POSTS = os.path.join(AQUI, "posts.json")
PUBLICADOS = os.path.join(AQUI, "publicados.json")
BASE_URL = os.environ.get("BASE_URL", "https://andrejr10-stack.github.io/profitanalyzers-publicar/")
GRAPH = os.environ.get("GRAPH_URL", "https://graph.facebook.com/v24.0")
ATRASO_MAXIMO = dt.timedelta(hours=6)
BRT = dt.timezone(dt.timedelta(hours=-3))


def log(msg):
    agora = dt.datetime.now(BRT).strftime("%Y-%m-%d %H:%M:%S BRT")
    print(f"[{agora}] {msg}", flush=True)


def ler_token():
    tok = os.environ.get("IG_ACCESS_TOKEN", "")
    if not tok and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                tok = winreg.QueryValueEx(k, "IG_ACCESS_TOKEN")[0]
        except OSError:
            tok = ""
    return tok.strip()


class ErroAPI(Exception):
    pass


def api(metodo, caminho, token, dados=None, params=None):
    url = f"{GRAPH}/{caminho.lstrip('/')}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    corpo = urllib.parse.urlencode(dados).encode() if dados is not None else None
    req = urllib.request.Request(url, data=corpo, method=metodo)
    req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            erro = json.loads(e.read().decode()).get("error", {})
            texto = f"{erro.get('type')} {erro.get('code')}/{erro.get('error_subcode')}: {erro.get('message')}"
        except Exception:
            texto = f"HTTP {e.code}"
        raise ErroAPI(f"{metodo} {caminho} -> {texto}") from None


def url_publica(arquivo):
    return BASE_URL.rstrip("/") + "/" + arquivo


def conferir_url(url):
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # rede
        return 0, str(e)


def conferir_midia(post):
    arquivos = list(post["arquivos"]) + ([post["capa"]] if post.get("capa") else [])
    ok = True
    for a in arquivos:
        st, ct = conferir_url(url_publica(a))
        log(f"  {post['id']} {a}: {st} {ct}")
        if st != 200:
            ok = False
    return ok


def carregar_publicados():
    if os.path.exists(PUBLICADOS):
        with open(PUBLICADOS, encoding="utf-8") as f:
            return json.load(f)
    return {}


def salvar_publicados(pub):
    with open(PUBLICADOS, "w", encoding="utf-8") as f:
        json.dump(pub, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ja_esta_na_conta(conta, token, legenda):
    """Confere os ultimos posts da conta: se a legenda ja esta la, nao publica de novo."""
    r = api("GET", f"{conta}/media", token, params={"fields": "id,caption,timestamp", "limit": 15})
    alvo = legenda.strip()
    for m in r.get("data", []):
        if (m.get("caption") or "").strip() == alvo:
            return m
    return None


def esperar_pronto(cid, token, limite_s):
    inicio = time.time()
    while True:
        r = api("GET", cid, token, params={"fields": "status_code,status"})
        sc = r.get("status_code")
        if sc == "FINISHED":
            return r
        if sc in ("ERROR", "EXPIRED"):
            raise ErroAPI(f"conteiner {cid} ficou {sc}: {r.get('status')}")
        if time.time() - inicio > limite_s:
            raise ErroAPI(f"conteiner {cid} nao ficou pronto em {limite_s}s (ultimo: {sc})")
        time.sleep(10)


def criar_conteiner(conta, post, token):
    """Cria o conteiner do post e devolve o id dele, ja FINISHED."""
    tipo, legenda = post["tipo"], post.get("legenda", "")
    if tipo == "STORY":
        # story nao tem legenda, enquete nem figurinha pela API: o texto vai na arte
        arquivo = post["arquivos"][0]
        if arquivo.lower().endswith((".mp4", ".mov")):
            dados, limite = {"media_type": "STORIES", "video_url": url_publica(arquivo)}, 900
        else:
            dados, limite = {"media_type": "STORIES", "image_url": url_publica(arquivo)}, 300
        r = api("POST", f"{conta}/media", token, dados)
        cid = r["id"]
        esperar_pronto(cid, token, limite)
    elif tipo == "IMAGE":
        r = api("POST", f"{conta}/media", token, {"image_url": url_publica(post["arquivos"][0]), "caption": legenda})
        cid = r["id"]
        esperar_pronto(cid, token, 300)
    elif tipo == "REELS":
        dados = {"media_type": "REELS", "video_url": url_publica(post["arquivos"][0]),
                 "caption": legenda, "share_to_feed": "true"}
        if post.get("capa"):
            dados["cover_url"] = url_publica(post["capa"])
        r = api("POST", f"{conta}/media", token, dados)
        cid = r["id"]
        esperar_pronto(cid, token, 900)
    elif tipo == "CAROUSEL":
        filhos = []
        for a in post["arquivos"]:
            r = api("POST", f"{conta}/media", token, {"image_url": url_publica(a), "is_carousel_item": "true"})
            filhos.append(r["id"])
        for f in filhos:
            esperar_pronto(f, token, 300)
        r = api("POST", f"{conta}/media", token, {"media_type": "CAROUSEL", "children": ",".join(filhos), "caption": legenda})
        cid = r["id"]
        esperar_pronto(cid, token, 300)
    else:
        raise ValueError(f"tipo desconhecido: {tipo}")
    log(f"  conteiner {cid} pronto (FINISHED)")
    return cid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simular", action="store_true", help="nao cria conteiner nem publica")
    ap.add_argument("--agora", help="horario ISO para simular (so com --simular)")
    ap.add_argument("--testar-conteiner", metavar="ID", help="cria o conteiner do post e para antes de publicar")
    a = ap.parse_args()

    with open(POSTS, encoding="utf-8") as f:
        cfg = json.load(f)
    conta, posts = cfg["conta"], cfg["posts"]
    publicados = carregar_publicados()

    if a.agora and not a.simular:
        sys.exit("--agora so vale junto com --simular")
    agora = dt.datetime.fromisoformat(a.agora) if a.agora else dt.datetime.now(dt.timezone.utc)

    token = ""
    if not a.simular:
        token = ler_token()
        if not token:
            sys.exit("Falta o token: variavel IG_ACCESS_TOKEN vazia (no GitHub, o segredo IG_ACCESS_TOKEN).")

    if a.testar_conteiner:
        post = next((p for p in posts if p["id"] == a.testar_conteiner), None)
        if not post:
            sys.exit(f"post {a.testar_conteiner} nao existe em posts.json")
        log(f"TESTE de conteiner do {post['id']} ({post['tipo']}), sem publicar")
        if not conferir_midia(post):
            sys.exit("midia fora do ar: teste parado")
        criar_conteiner(conta, post, token)
        log("TESTE ok. Nada foi publicado; o conteiner expira sozinho.")
        return 0

    falhas = 0
    for post in posts:
        pid = post["id"]
        quando = dt.datetime.fromisoformat(post["quando"])
        if pid in publicados:
            if publicados[pid].get("perdido"):
                log(f"{pid}: perdeu o horario (registrado em publicados.json), pulo")
            else:
                log(f"{pid}: ja publicado ({publicados[pid].get('media_id')}), pulo")
            continue
        if agora < quando:
            falta = quando - agora
            if falta <= dt.timedelta(hours=3):
                log(f"{pid}: sai em {falta}; conferindo a midia antes")
                if not conferir_midia(post):
                    log(f"{pid}: ALERTA midia fora do ar antes da hora")
                    falhas += 1
            else:
                log(f"{pid}: agendado para {post['quando']}")
            continue
        if agora - quando > ATRASO_MAXIMO:
            log(f"{pid}: AVISO passou {agora - quando} do horario ({post['quando']}). Mais de 6 h: NAO publico. Publique a mao se ainda fizer sentido.")
            if not a.simular:
                # registra uma vez so, e a rodada termina com falha para o GitHub avisar o dono por e-mail
                publicados[pid] = {"perdido": True, "visto_em": agora.isoformat(timespec="seconds")}
                salvar_publicados(publicados)
                falhas += 1
            continue

        log(f"{pid}: chegou a hora ({post['quando']}), tipo {post['tipo']}")
        if a.simular:
            ok = conferir_midia(post)
            log(f"{pid}: [simulacao] publicaria agora ({len(post['arquivos'])} arquivo(s), legenda de {len(post.get('legenda', ''))} caracteres). Midia {'ok' if ok else 'COM FALHA'}")
            falhas += 0 if ok else 1
            continue
        try:
            # story nao tem legenda nem aparece em /media: a protecao contra repetir e so o publicados.json
            achado = None if post["tipo"] == "STORY" else ja_esta_na_conta(conta, token, post["legenda"])
            if achado:
                log(f"{pid}: a legenda ja esta na conta (midia {achado['id']}); registro sem publicar de novo")
                publicados[pid] = {"media_id": achado["id"], "publicado_em": achado.get("timestamp"), "obs": "achado na conta"}
                salvar_publicados(publicados)
                continue
            if not conferir_midia(post):
                raise ErroAPI("midia fora do ar")
            cid = criar_conteiner(conta, post, token)
            r = api("POST", f"{conta}/media_publish", token, {"creation_id": cid})
            mid = r["id"]
            publicados[pid] = {"media_id": mid, "publicado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
            salvar_publicados(publicados)
            try:
                link = api("GET", mid, token, params={"fields": "permalink"}).get("permalink")
            except ErroAPI:
                link = None
            log(f"{pid}: PUBLICADO midia {mid} {link or ''}")
        except (ErroAPI, KeyError) as e:
            falhas += 1
            log(f"{pid}: ERRO {e}. Tento de novo na proxima rodada.")

    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
