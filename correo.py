"""
Lee los emails de alertas de Idealista ("Nuevo piso en tu búsqueda") desde
Gmail por IMAP y los convierte en anuncios con el mismo formato que la API.

Necesita:
  GMAIL_USER          tu dirección de Gmail
  GMAIL_APP_PASSWORD  una "contraseña de aplicación" de Google (16 letras)
"""
from __future__ import annotations

import email
import email.policy
import html
import imaplib
import os
import re
from datetime import date, timedelta

IMAP_HOST = "imap.gmail.com"
REMITENTE = "idealista.com"

_RE_ID = re.compile(r"idealista\.com/inmueble/(\d+)/")
_RE_PRECIO = re.compile(r"([\d.]+)\s*€\s*/\s*mes")
_RE_HAB = re.compile(r"(\d+)\s*hab")
_RE_M2 = re.compile(r"(\d+(?:[.,]\d+)?)\s*m²")


def _texto(fragmento: str) -> list[str]:
    s = re.sub(r"<!--.*?-->", " ", fragmento, flags=re.S)
    s = re.sub(r"<(style|script)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", "\n", s)
    s = html.unescape(s)
    return [" ".join(l.split()) for l in s.splitlines() if l.strip()]


def _num(txt: str) -> float:
    return float(txt.replace(".", "").replace(",", "."))


def anuncios_de_html(cuerpo: str) -> list[dict]:
    """Extrae los anuncios de un email de alerta de Idealista."""
    # ¿La búsqueda guardada tiene el filtro "solo cocina equipada"?
    solo_cocina = "solo-cocina-equipada" in cuerpo

    # Orden de aparición de cada anuncio en el email
    ids = list(dict.fromkeys(_RE_ID.findall(cuerpo)))
    posiciones = [cuerpo.find(f"/inmueble/{i}/") for i in ids]
    anuncios = []
    for k, pid in enumerate(ids):
        ini = cuerpo.rfind("<a", 0, posiciones[k])
        fin = posiciones[k + 1] if k + 1 < len(ids) else len(cuerpo)
        if k + 1 < len(ids):
            fin = cuerpo.rfind("<a", 0, fin)
        trozo = cuerpo[ini:fin]

        titulo = ""
        m = re.search(r'title="([^"]+)"', trozo)
        if m:
            titulo = html.unescape(m.group(1)).strip()

        lineas = _texto(trozo)
        precio = rooms = size = None
        detalles = descripcion = ""
        for n, l in enumerate(lineas):
            if precio is None and (mp := _RE_PRECIO.search(l)):
                precio = _num(mp.group(1))
                # la línea siguiente suele ser "3 hab. 60 m² 4ª planta ..."
                if n + 1 < len(lineas) and ("hab" in lineas[n + 1] or "m²" in lineas[n + 1]):
                    detalles = lineas[n + 1]
                    resto = lineas[n + 2:]
                    if "Contactar" in resto:
                        resto = resto[: resto.index("Contactar")]
                    descripcion = " ".join(resto)
                break
        if mh := _RE_HAB.search(detalles):
            rooms = int(mh.group(1))
        if mm := _RE_M2.search(detalles):
            size = _num(mm.group(1))

        foto = None
        mi = re.search(r'<img[^>]+src="(https://img\d*\.idealista\.com/[^"]+)"', trozo)
        if mi:
            foto = html.unescape(mi.group(1))

        # "Piso en Calle X, 10, Barrio, Municipio" → la última parte es el municipio
        partes = [p.strip() for p in titulo.split(",")]
        anuncios.append({
            "origen": "correo",
            "propertyCode": pid,
            "url": f"https://www.idealista.com/inmueble/{pid}/",
            "price": precio,
            "rooms": rooms,
            "size": size,
            "detalles_txt": detalles,
            "address": titulo,
            "municipality": partes[-1] if len(partes) > 1 else "",
            "description": descripcion,
            "thumbnail": foto,
            "solo_cocina": solo_cocina,
        })
    return anuncios


def anuncios_de_eml(datos: bytes) -> list[dict]:
    msg = email.message_from_bytes(datos, policy=email.policy.default)
    if REMITENTE not in (msg.get("From") or ""):
        return []
    parte = msg.get_body(("html",))
    return anuncios_de_html(parte.get_content()) if parte else []


def leer_gmail(dias: int = 3) -> list[dict]:
    """Descarga las alertas de Idealista de los últimos días (sin marcarlas como leídas)."""
    usuario = os.environ["GMAIL_USER"].strip()
    clave = os.environ["GMAIL_APP_PASSWORD"].replace(" ", "").strip()
    # IMAP exige el mes en inglés (no usamos strftime porque depende del idioma)
    meses = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    d = date.today() - timedelta(days=dias)
    desde = f"{d.day:02d}-{meses[d.month - 1]}-{d.year}"

    anuncios: list[dict] = []
    with imaplib.IMAP4_SSL(IMAP_HOST) as imap:
        imap.login(usuario, clave)
        # "[Gmail]/Todos" incluiría también los archivados; INBOX basta normalmente
        imap.select("INBOX", readonly=True)
        _, datos = imap.search(None, f'(FROM "{REMITENTE}" SINCE {desde})')
        ids = datos[0].split()
        print(f"Correos de Idealista en los últimos {dias} días: {len(ids)}")
        for num in ids:
            _, partes = imap.fetch(num, "(BODY.PEEK[])")
            for p in partes:
                if isinstance(p, tuple):
                    anuncios.extend(anuncios_de_eml(p[1]))
    return anuncios
