<p align="center">
  <a href="https://soul23.mx">
    <picture>
      <source
        media="(prefers-color-scheme: dark)"
        srcset="https://raw.githubusercontent.com/marcogll/mg_data_storage/refs/heads/main/soul23/logo/soul23_logo_wh.png">
      <source
        media="(prefers-color-scheme: light)"
        srcset="https://raw.githubusercontent.com/marcogll/mg_data_storage/refs/heads/main/soul23/logo/soul23_logo_blk.png">
      <img
        src="https://raw.githubusercontent.com/marcogll/mg_data_storage/refs/heads/main/soul23/logo/soul23_logo_blk.png"
        width="110"
        alt="Soul:23">
    </picture>
  </a>
</p>

<h1 align="center">Fizzy → Telegram Bot</h1>


[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](https://github.com/the-shop/mitnc/blob/main/LICENSE)

<p align="center">
  Bot de Telegram para ver y crear tareas de Fizzy (kanban) sin entrar a la app.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3a3a3a?style=flat-square&logo=python&logoColor=white">
  <img src="https://img.shields.io/badge/Telegram-3a3a3a?style=flat-square&logo=telegram&logoColor=white">
</p>

---

## Description

Bot de Telegram para gestionar tareas de Fizzy (kanban) sin entrar a la app: crea cards completas con board, columna, título, descripción, link de referencia y checklist de steps mediante asistente por botones; consulta el estado de proyectos con detalle de cada tarea abierta.

Usa polling (sin webhook), por lo que basta con un contenedor con salida a internet. Implementado con python-telegram-bot y la API de Fizzy.

## Comandos

- **`/tarea`** — asistente por botones para crear una card:
  1. Elige el board (proyecto)
  2. Elige la columna (status)
  3. Escribe el título
  4. Escribe la descripción (o toca "Sin descripción")
  5. Escribe un link de referencia (o toca "Sin link" — se agrega al final de la descripción)
  6. Elige si quiere agregar steps/checklist ("➕ Agregar steps" / "No, crear ya")
     - Si agrega, escribe cada step y después de cada uno elige "➕ Otro step" o "Listo, crear"
  7. El bot crea la card en Fizzy, la mueve a la columna elegida, crea los steps y responde con el resumen y el link.

- **`/status`** — ver el estado de un proyecto:
  1. Elige el board
  2. Ve la lista de tareas abiertas (con su columna actual) como botones
  3. Toca una para ver detalle: columna, asignados, tags, última actividad, link
  4. Botón "Más ➡️" si hay más de una página, "⬅️ Boards" para regresar

- **`/cancel`** — cancela el flujo en curso (dentro de `/tarea` o `/status`).

## Setup

```bash
cd fizzy_bot
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edita .env con tus datos reales
```

Consigue tus datos:

1. **`TELEGRAM_BOT_TOKEN`**: habla con [@BotFather](https://t.me/BotFather) en Telegram → `/newbot`.
2. **`FIZZY_ACCOUNT_SLUG`**: entra a Fizzy en el navegador, la URL se ve así:
   `https://app.fizzy.do/897362094/boards` → el slug es `897362094`.
3. **`FIZZY_API_TOKEN`**: en Fizzy, ve a tu perfil → sección API → "Personal access tokens" →
   "Generate new access token" → elige permiso **Read + Write** (necesario para que `/tarea`
   pueda crear cards; si solo quieres `/status`, con `Read` alcanza).
4. **`ALLOWED_CHAT_IDS`** (opcional pero recomendado): para saber tu `chat_id` y el de tu
   socia, hablen con [@userinfobot](https://t.me/userinfobot) en Telegram, o corran el bot
   sin restricción una vez y revisen los logs (`update.effective_chat.id`).

Cargar variables y correr:

```bash
export $(cat .env | xargs)   # o usa python-dotenv / systemd EnvironmentFile
python bot.py
```

## Correrlo 24/7

Recomendado: un contenedor Docker en tu homelab (mismo patrón que ya usas con
n8n/Coolify), o un servicio `systemd` con `Restart=always`. Ejemplo mínimo de
`Dockerfile`:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py .
CMD ["python", "bot.py"]
```

El bot usa **polling** (no requiere webhook público ni Tailscale), así que basta con
que el contenedor tenga salida a internet.

## Roadblocks

### API token no funciona en instancia self-hosted

En la instancia cloud (`app.fizzy.do`), la API acepta `Authorization: Bearer <token>`. En la
instancia self-hosted (`fizzy.soul23.cloud`), el módulo de autenticación de Rails rechaza el
token:

```
Filter chain halted as :require_authentication rendered or redirected
```

El token se ve reflejado en el perfil y existe en la DB, pero el `Authentication` concern de
Fizzy no lo procesa como mecanismo de auth en las rutas web — solo acepta cookies de sesión
(`_fizzy_session`). Las rutas existen, los templates JSON (`index.json.jbuilder`) están, pero
sin sesión no pasan el filtro.

### Cookie de sesión HttpOnly

La cookie `_fizzy_session` tiene flag `HttpOnly`, por lo que `document.cookie` no puede
leerla desde JavaScript. Se puede copiar manualmente desde DevTools → Network →
Request Headers → `Cookie:`, pero la cookie expira y hay que renovarla periódicamente.

**La API desde el navegador funciona correctamente** — el fetch a `/1/boards` con
`Accept: application/json` devuelve JSON real con los boards.

## Next steps

- [ ] **Autenticación por cookie de sesión** — modificar el bot para leer `FIZZY_SESSION_COOKIE`
      del `.env` y enviarla como `Cookie` header en vez de `Authorization: Token`.
      Requiere refrescar la cookie manualmente cuando expire.
- [ ] **Login programático** — que el bot se autologuee vía magic link (POST a `/session`)
      usando credenciales de la cuenta, para no depender de cookies manuales.
- [ ] **Asignar responsable** — ya implementado en el flujo de `/tarea` (backend), falta
      probarlo end-to-end cuando la auth funcione.
- [ ] **Notificaciones automáticas** — un worker que haga polling a `/activities` y avise
      por Telegram cuando haya cambios. Alternativa: webhooks de Fizzy → n8n → Telegram.
- [ ] **Filtro cards cerradas** — opción en `/status` para mostrar también cards cerradas
      (hoy solo muestra abiertas con `indexed_by=all`).
