# 🏠 Bot de alquileres – Zona sur de Madrid

Cada mañana busca en **Idealista** pisos en alquiler que se alquilan **solo con la cocina equipada (resto sin amueblar)** en los distritos del sur de la capital y en los municipios del sur. Te manda los **anuncios nuevos por Telegram**, con foto, precio y enlace.

Funciona gratis en **GitHub Actions**: no hace falta tener el ordenador encendido.

## Cómo funciona

1. Pide a la API oficial de Idealista los alquileres con `furnished=furnishedKitchen`, que es el filtro oficial de "solo cocina equipada".
2. Se queda solo con los anuncios de las zonas que hay en `config.yaml`:
   - **Distritos:** Arganzuela, Carabanchel, Latina, Usera, Villaverde, Puente de Vallecas y Villa de Vallecas.
   - **Municipios:** Getafe, Leganés, Alcorcón, Móstoles, Fuenlabrada, Parla, Pinto, Valdemoro, Humanes, Arroyomolinos y Moraleja.
3. Por seguridad, descarta los anuncios cuyo texto diga "totalmente amueblado" o algo parecido.
4. Te avisa solo de los anuncios que aún no has visto. La lista de vistos se guarda en `seen.json`.

## Puesta en marcha (unos 15 minutos)

### 1. Clave de la API de Idealista
Pídela en <https://developers.idealista.com/access-request>. Es gratis y suelen tardar unos días. Te darán una **API key** y un **secret**.

> La cuota gratuita suele ser de unas **100 peticiones al mes**. Con la configuración por defecto (1 búsqueda y como mucho 2 páginas al día) gastas unas 60 al mes como máximo.

### 2. Bot de Telegram
1. En Telegram, habla con **@BotFather**, envía `/newbot` y sigue los pasos. Al terminar te da el **token**.
2. Escribe cualquier cosa a tu bot nuevo.
3. Abre `https://api.telegram.org/bot<TOKEN>/getUpdates` en el navegador. Busca `"chat":{"id": 123456789` y apunta ese número: es tu **chat_id**.

### 3. Subirlo a GitHub
1. Crea un repositorio **privado** en GitHub y sube esta carpeta.
2. En el repo, ve a **Settings → Secrets and variables → Actions → New repository secret** y crea estos cuatro secretos:

| Nombre | Valor |
|---|---|
| `IDEALISTA_API_KEY` | tu API key |
| `IDEALISTA_API_SECRET` | tu secret |
| `TELEGRAM_BOT_TOKEN` | el token de BotFather |
| `TELEGRAM_CHAT_ID` | tu chat_id |

3. Ve a **Actions → Alquileres zona sur → Run workflow** para probarlo. A partir de ahí se ejecuta solo cada día sobre las 8–9 de la mañana.

## Fuente alternativa: alertas por email (sin clave de la API)

Si no tienes clave de la API, el bot puede leer los emails de alerta de Idealista ("¡Nuevo piso en tu búsqueda!") de tu Gmail y reenviarte a Telegram los pisos que cumplan tus filtros. Revisa el correo **cada 30 minutos, de 7 a 24 h**.

1. **En Idealista**, guarda una búsqueda con el filtro *Amueblado → Solo cocina equipada* y la zona que quieras, y activa los **avisos inmediatos** por email.
2. **En Google**, activa la verificación en dos pasos y crea una **contraseña de aplicación** en <https://myaccount.google.com/apppasswords>. Son 16 letras.
3. **En GitHub**, añade dos secretos más:

| Nombre | Valor |
|---|---|
| `GMAIL_USER` | tu dirección de Gmail |
| `GMAIL_APP_PASSWORD` | la contraseña de aplicación |

El bot solo **lee** los correos de idealista.com: no los borra ni los marca como leídos. Sobre ellos aplica tus filtros de `config.yaml` (precio, habitaciones, m² y frases a descartar). La zona la decide tu búsqueda guardada en Idealista.

Si tienes las dos cosas (API y correo), el bot usa ambas fuentes y no repite pisos.

> Consumo: en un repo privado, GitHub Actions da 2.000 minutos gratis al mes. Este horario gasta unos 1.100.

## Personalizar
Todo se cambia en **`config.yaml`**:
- `precio_max`, `tamano_min`, `habitaciones_min`: tu presupuesto y lo que necesitas.
- `municipios` / `distritos_madrid`: añade o quita zonas.
- `desde`: antigüedad de los anuncios (`T` = último día, `Y` = últimos 2 días, `W` = última semana).
- `excluir_si_contiene`: frases que hacen descartar un anuncio.

Para cambiar la hora, edita la línea `cron` de `.github/workflows/alquileres.yml`. Está en hora UTC.

## Probarlo en tu ordenador
```bash
pip install -r requirements.txt
export IDEALISTA_API_KEY=... IDEALISTA_API_SECRET=...
python bot.py --dry-run      # muestra los anuncios por pantalla, no envía nada
```

## Notas
- GitHub desactiva los workflows programados si el repositorio pasa 60 días sin actividad. Los commits diarios de `seen.json` cuentan como actividad. Si aun así se desactiva, te llegará un email y basta con reactivarlo.
- La primera ejecución puede mandar bastantes anuncios. Hay un tope de 40 mensajes por día y los que sobren llegan al día siguiente.
