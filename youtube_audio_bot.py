"""
Bot de Telegram para descargar audio de YouTube
Deploy en Render.com como Background Worker
"""

import os
import asyncio
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)
import yt_dlp

# ─── CONFIGURACIÓN ───────────────────────────────────────────────────────────
BOT_TOKEN = os.environ.get("BOT_TOKEN")   # Variable de entorno en Render
DOWNLOAD_DIR = "/tmp/downloads"            # /tmp es escribible en Render
MAX_FILE_MB = 50
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

os.makedirs(DOWNLOAD_DIR, exist_ok=True)

FORMATS = {
    "opus_128":  {"codec": "opus",   "bitrate": "128", "label": "🎵 Opus  128 kbps"},
    "opus_64":   {"codec": "opus",   "bitrate": "64",  "label": "🎵 Opus   64 kbps"},
    "opus_32":   {"codec": "opus",   "bitrate": "32",  "label": "🎵 Opus   32 kbps"},
    "vorbis_192":{"codec": "vorbis", "bitrate": "192", "label": "🎶 Vorbis 192 kbps"},
    "vorbis_128":{"codec": "vorbis", "bitrate": "128", "label": "🎶 Vorbis 128 kbps"},
    "vorbis_64": {"codec": "vorbis", "bitrate": "64",  "label": "🎶 Vorbis  64 kbps"},
    "mp3_320":   {"codec": "mp3",    "bitrate": "320", "label": "🎸 MP3   320 kbps"},
    "mp3_192":   {"codec": "mp3",    "bitrate": "192", "label": "🎸 MP3   192 kbps"},
    "mp3_128":   {"codec": "mp3",    "bitrate": "128", "label": "🎸 MP3   128 kbps"},
}

CODEC_EXT = {"opus": "ogg", "vorbis": "ogg", "mp3": "mp3"}


def is_youtube_url(text: str) -> bool:
    return any(d in text for d in ["youtube.com/watch", "youtu.be/", "youtube.com/shorts"])

def build_format_keyboard(url: str) -> InlineKeyboardMarkup:
    buttons, row = [], []
    for key, fmt in FORMATS.items():
        row.append(InlineKeyboardButton(fmt["label"], callback_data=f"{key}|{url}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(buttons)

def get_video_info(url: str) -> dict:
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
        return ydl.extract_info(url, download=False)

def download_audio(url: str, codec: str, bitrate: str, out_dir: str) -> str:
    out_template = os.path.join(out_dir, "%(id)s.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": out_template,
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": codec, "preferredquality": bitrate}],
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        video_id = info["id"]

    ext = CODEC_EXT[codec]
    for candidate in [
        os.path.join(out_dir, f"{video_id}.{ext}"),
        os.path.join(out_dir, f"{video_id}.opus"),
        os.path.join(out_dir, f"{video_id}.ogg"),
        os.path.join(out_dir, f"{video_id}.mp3"),
    ]:
        if os.path.exists(candidate):
            return candidate

    raise FileNotFoundError(f"Archivo no encontrado para {video_id}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 ¡Hola! Soy un bot descargador de audio de YouTube.\n\n"
        "📎 Envíame un enlace de YouTube y elige el formato.\n"
        "Soporto: *Opus*, *Vorbis* y *MP3* en varios bitrates.\n\n"
        "Usa /help para más info.",
        parse_mode="Markdown"
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "ℹ️ *Cómo usar el bot:*\n\n"
        "1. Pega un enlace de YouTube\n"
        "2. Elige el codec (Opus / Vorbis / MP3)\n"
        "3. Elige la calidad en kbps\n"
        "4. ¡Espera y descarga!\n\n"
        "*Codecs:*\n"
        "• *Opus* — Mejor calidad a bajo bitrate\n"
        "• *Vorbis* — Formato abierto, buena calidad\n"
        "• *MP3* — Compatible con todo\n\n"
        f"⚠️ Límite: {MAX_FILE_MB} MB",
        parse_mode="Markdown"
    )

async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    if not is_youtube_url(url):
        await update.message.reply_text("❌ No parece un enlace de YouTube válido. Inténtalo de nuevo.")
        return

    msg = await update.message.reply_text("🔍 Obteniendo información del video...")
    try:
        info = await asyncio.get_event_loop().run_in_executor(None, get_video_info, url)
        title = info.get("title", "Sin título")
        mins, secs = divmod(info.get("duration", 0), 60)
        await msg.edit_text(
            f"🎬 *{title}*\n⏱ Duración: {mins}:{secs:02d}\n\nElige el formato de audio:",
            parse_mode="Markdown",
            reply_markup=build_format_keyboard(url)
        )
    except Exception as e:
        logger.error(f"Error info: {e}")
        await msg.edit_text("❌ No pude obtener información del video. ¿El link es correcto?")

async def handle_format_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    try:
        fmt_key, url = query.data.split("|", 1)
    except ValueError:
        await query.edit_message_text("❌ Error interno. Intenta de nuevo.")
        return

    fmt = FORMATS.get(fmt_key)
    if not fmt:
        await query.edit_message_text("❌ Formato no reconocido.")
        return

    await query.edit_message_text(
        f"⏬ Descargando en *{fmt['label'].strip()}*...\nEsto puede tardar unos segundos ⏳",
        parse_mode="Markdown"
    )

    try:
        filepath = await asyncio.get_event_loop().run_in_executor(
            None, download_audio, url, fmt["codec"], fmt["bitrate"], DOWNLOAD_DIR
        )
        file_size_mb = os.path.getsize(filepath) / (1024 * 1024)

        if file_size_mb > MAX_FILE_MB:
            os.remove(filepath)
            await query.edit_message_text(
                f"❌ El archivo pesa {file_size_mb:.1f} MB, supera el límite de {MAX_FILE_MB} MB.\n"
                "Prueba con un bitrate menor."
            )
            return

        await query.edit_message_text(f"📤 Enviando archivo ({file_size_mb:.1f} MB)...")
        with open(filepath, "rb") as f:
            await context.bot.send_audio(
                chat_id=query.message.chat_id,
                audio=f,
                caption=f"🎵 {fmt['label'].strip()}",
            )
        os.remove(filepath)
        await query.edit_message_text("✅ ¡Listo! Audio enviado correctamente.")

    except Exception as e:
        logger.error(f"Error descarga: {e}")
        await query.edit_message_text(
            "❌ Error durante la descarga.\n"
            "El video puede ser privado, tener restricción de edad o ser muy largo."
        )


def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN no definido. Agrégalo en las variables de entorno de Render.")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))
    app.add_handler(CallbackQueryHandler(handle_format_selection))

    logger.info("🤖 Bot iniciado correctamente.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
