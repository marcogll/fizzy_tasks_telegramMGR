# Fizzy → Telegram bot

Bot de Telegram para que tú y tu socia vean y creen tareas de Fizzy sin entrar a la app.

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

## Notas / siguientes pasos posibles

- Ahora mismo `/status` muestra las cards **abiertas** de un board (`indexed_by=all`
  filtra "Maybe?", "Not Now" y "Done"). Si quieres ver *todo* incluyendo cerradas,
  se puede agregar un filtro extra.
- Para el caso que mencionaste de **notificaciones automáticas cuando cambia el
  status** (avisar por Telegram sin que nadie tenga que pedir `/status`), eso requiere
  un segundo proceso: o (a) un job que haga polling a `GET /activities` cada N minutos
  y compare contra el último `id` visto, o (b) si tu plan de Fizzy expone `webhooks`
  (está listado en el índice de la API pero no lo revisé a fondo), sería más eficiente
  registrar un webhook que le pegue a un endpoint tuyo (por ejemplo un workflow n8n)
  y desde ahí reenviar a Telegram. Si quieres, en el siguiente paso reviso la sección
  de `webhooks` de la doc y lo integramos con tu n8n en vez de un poller separado.
