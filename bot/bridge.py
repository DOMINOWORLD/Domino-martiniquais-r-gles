#!/usr/bin/env python3
"""
Pont Telegram <-> Claude Code.

Ecoute les messages entrants sur Telegram et les relaie a la CLI `claude`
(Claude Code) en mode non-interactif. Renvoie les resultats a l'expediteur.

SECURITE : seuls les user IDs listes dans ALLOWED_USER_IDS peuvent interagir
avec ce bot. Toute personne capable d'envoyer un message au bot devient
effectivement un utilisateur de Claude Code sur la machine hote.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# --- Configuration ----------------------------------------------------------

load_dotenv(Path(__file__).parent / ".env")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_IDS = {
    int(x.strip())
    for x in os.environ.get("ALLOWED_USER_IDS", "").split(",")
    if x.strip().isdigit()
}
CLAUDE_CLI = os.environ.get("CLAUDE_CLI", "claude")
WORKING_DIR = Path(
    os.environ.get("CLAUDE_WORKING_DIR", str(Path.home()))
).expanduser()
CLAUDE_TIMEOUT = int(os.environ.get("CLAUDE_TIMEOUT_SECONDS", "900"))

TELEGRAM_MAX_MESSAGE = 4000  # marge sous la limite de 4096 caracteres

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("claude-telegram-bridge")

# Processus Claude actifs indexes par chat_id, pour que /cancel les arrete.
active_jobs: dict[int, asyncio.subprocess.Process] = {}


# --- Autorisation -----------------------------------------------------------


def is_authorized(update: Update) -> bool:
    user = update.effective_user
    if user is None:
        return False
    if not ALLOWED_USER_IDS:
        log.warning("ALLOWED_USER_IDS est vide - aucun acces accorde.")
        return False
    return user.id in ALLOWED_USER_IDS


# --- Utilitaires ------------------------------------------------------------


async def send_chunked(update: Update, text: str) -> None:
    """Decoupe les messages longs pour respecter la limite Telegram (4096)."""
    if not text:
        return
    for i in range(0, len(text), TELEGRAM_MAX_MESSAGE):
        chunk = text[i : i + TELEGRAM_MAX_MESSAGE]
        await update.effective_chat.send_message(chunk)


# --- Handlers ---------------------------------------------------------------


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not is_authorized(update):
        user_id = user.id if user else "?"
        await update.message.reply_text(
            "Acces refuse.\n\n"
            f"Votre user ID Telegram est : {user_id}\n"
            "Ajoutez-le a ALLOWED_USER_IDS dans le fichier .env du serveur, "
            "puis redemarrez le service."
        )
        return
    await update.message.reply_text(
        "Pont Telegram <-> Claude Code actif.\n\n"
        "Envoyez-moi n'importe quelle consigne et je la transmets a Claude Code. "
        "Les resultats (texte, fichiers modifies, commits, etc.) vous reviendront ici.\n\n"
        "Commandes disponibles :\n"
        "/help - afficher l'aide\n"
        "/cancel - interrompre la tache en cours\n"
        "/whoami - afficher votre user ID\n"
        "/pwd - afficher le repertoire de travail"
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    await update.message.reply_text(
        "Exemples de consignes :\n\n"
        '- "Lis le fichier README.md et resume-le"\n'
        '- "Cree un fichier notes.txt avec ... "\n'
        '- "Liste les branches git"\n'
        '- "Fais un commit des changements en cours"\n\n'
        f"Repertoire de travail : `{WORKING_DIR}`\n"
        f"Timeout par tache : {CLAUDE_TIMEOUT}s\n\n"
        "Utilisez /cancel pour interrompre une tache qui tourne trop longtemps.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None:
        return
    authorized = "autorise" if user.id in ALLOWED_USER_IDS else "NON autorise"
    await update.message.reply_text(
        f"User ID : `{user.id}`\n"
        f"Nom : {user.full_name}\n"
        f"Statut : {authorized}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_pwd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    await update.message.reply_text(f"Repertoire de travail :\n`{WORKING_DIR}`",
                                    parse_mode=ParseMode.MARKDOWN)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return
    chat_id = update.effective_chat.id
    proc = active_jobs.get(chat_id)
    if proc and proc.returncode is None:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            proc.kill()
        await update.message.reply_text("Tache en cours interrompue.")
    else:
        await update.message.reply_text("Aucune tache en cours.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        log.info(
            "Refus message de user_id=%s (non autorise)",
            update.effective_user.id if update.effective_user else "?",
        )
        return

    prompt = update.message.text
    if not prompt:
        return

    chat_id = update.effective_chat.id
    log.info("[%s] prompt: %s", update.effective_user.id, prompt[:200])

    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("Claude Code travaille...")

    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            CLAUDE_CLI,
            "-p",
            prompt,
            "--output-format",
            "text",
            "--dangerously-skip-permissions",
            cwd=str(WORKING_DIR),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        active_jobs[chat_id] = proc

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=CLAUDE_TIMEOUT
            )
        except asyncio.TimeoutError:
            proc.kill()
            await status_msg.edit_text(
                f"Timeout : la tache a depasse {CLAUDE_TIMEOUT}s et a ete tuee."
            )
            return

        output = stdout.decode(errors="replace").strip()
        errors = stderr.decode(errors="replace").strip()

        if proc.returncode != 0 and not output:
            await status_msg.edit_text(
                f"Claude Code a retourne le code d'erreur {proc.returncode}."
            )
            if errors:
                await send_chunked(update, f"stderr:\n{errors}")
            return

        await status_msg.delete()
        if output:
            await send_chunked(update, output)
        else:
            await update.message.reply_text("Termine (pas de sortie textuelle).")

        if errors:
            log.info("stderr: %s", errors[:500])

    except FileNotFoundError:
        await status_msg.edit_text(
            f"Commande Claude Code introuvable : `{CLAUDE_CLI}`\n"
            "Verifiez qu'elle est installee et accessible dans le PATH du service.",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("Erreur lors de l'appel a Claude Code")
        await status_msg.edit_text(f"Erreur : {exc}")
    finally:
        active_jobs.pop(chat_id, None)


# --- Main -------------------------------------------------------------------


def main() -> None:
    if not TELEGRAM_BOT_TOKEN:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN est vide. Copiez bot/.env.example vers bot/.env "
            "et renseignez le jeton obtenu aupres de @BotFather."
        )
    if not ALLOWED_USER_IDS:
        raise SystemExit(
            "ALLOWED_USER_IDS est vide. Ajoutez au moins votre user ID Telegram "
            "dans bot/.env avant de lancer le bot, sinon personne ne pourra "
            "l'utiliser (refus par securite)."
        )

    log.info("User IDs autorises : %s", sorted(ALLOWED_USER_IDS))
    log.info("Repertoire de travail Claude Code : %s", WORKING_DIR)
    log.info("Binaire Claude Code : %s", CLAUDE_CLI)

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("whoami", cmd_whoami))
    app.add_handler(CommandHandler("pwd", cmd_pwd))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    log.info("Pont Telegram <-> Claude Code demarre.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
