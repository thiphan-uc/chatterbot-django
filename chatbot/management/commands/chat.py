from django.core.management.base import BaseCommand
from pathlib import Path
import os
import tempfile

# --- Ensure spaCy English model exists (auto-download if missing) ---
try:
    import spacy
    spacy.load("en_core_web_sm", exclude=["ner"])
except Exception:
    try:
        from spacy.cli import download as spacy_download
        spacy_download("en_core_web_sm")
    except Exception as e:
        raise RuntimeError(
            "spaCy model 'en_core_web_sm' is required.\n"
            "Run: python -m spacy download en_core_web_sm"
        ) from e

from chatterbot import ChatBot
from chatterbot.trainers import ChatterBotCorpusTrainer, ListTrainer
from sqlalchemy.exc import OperationalError as SAOperationalError  # for disk I/O fallback


class Command(BaseCommand):
    help = (
        "Terminal chat client.\n"
        "Use --train (quick) or --train-all (full). --reset to wipe the bot's DB.\n"
        "Use --snapshot to save current DB → data/db_good.sqlite3; --restore to load it."
    )

    def add_arguments(self, p):
        p.add_argument("--train", action="store_true", help="Train on greetings + conversations.")
        p.add_argument("--train-all", action="store_true", help="Train on the full English corpus.")
        p.add_argument("--reset", action="store_true", help="Delete bot DB then retrain.")
        p.add_argument("--snapshot", action="store_true", help="Save DB to data/db_good.sqlite3.")
        p.add_argument("--restore", action="store_true", help="Restore DB from data/db_good.sqlite3.")

    def handle(self, *args, **o):
        # Project root and DB folder
        base_dir = Path(__file__).resolve().parents[3]  # where manage.py sits
        db_dir = base_dir / "data"
        db_dir.mkdir(parents=True, exist_ok=True)
        db_path = db_dir / "db.sqlite3"
        good_path = db_dir / "db_good.sqlite3"

        # Optional restore FIRST so subsequent actions use the restored DB.
        if o["restore"]:
            if good_path.exists():
                from shutil import copyfile
                copyfile(good_path, db_path)
                self.stdout.write(self.style.SUCCESS("Restored DB from data/db_good.sqlite3"))
            else:
                self.stdout.write(self.style.WARNING("No snapshot found at data/db_good.sqlite3"))

        # Optional reset
        if o["reset"] and db_path.exists():
            try:
                db_path.unlink()
                self.stdout.write(self.style.WARNING("Deleted existing data/db.sqlite3"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Could not delete DB: {e}"))

        # --- Build bot with safe defaults ---
        def make_bot(uri):
            return ChatBot(
                "TerminalBot",
                storage_adapter="chatterbot.storage.SQLStorageAdapter",
                database_uri=uri,
                logic_adapters=[
                    {
                        "import_path": "chatterbot.logic.BestMatch",
                        "default_response": "Hmm, not sure yet—could you rephrase?",
                        "maximum_similarity_threshold": 0.55,  # more eager to match
                        "response_selection_method": "chatterbot.response_selection.get_most_frequent_response",
                    },
                    {"import_path": "chatterbot.logic.TimeLogicAdapter"},
                    {"import_path": "chatterbot.logic.MathematicalEvaluation"},
                ],
                read_only=True,  # don't learn during casual chats (prevents drift)
            )

        uri = f"sqlite:///{db_path}"
        try:
            bot = make_bot(uri)
        except SAOperationalError as e:
            # Fallback: use a guaranteed-writable temp directory
            if "disk I/O error" in str(e).lower():
                tmp_db = Path(tempfile.gettempdir()) / "chatterbot_fallback.sqlite3"
                self.stdout.write(self.style.WARNING(f"SQLite I/O error; falling back to {tmp_db}"))
                uri = f"sqlite:///{tmp_db}"
                bot = make_bot(uri)
            else:
                raise

        # Train
        if o["train_all"]:
            self._train_full(bot)
        elif o["train"] or not db_path.exists() or os.path.getsize(db_path) < 2048:
            self._train_min(bot)
        else:
            self.stdout.write(self.style.SUCCESS("Using existing trained database."))

        # Optional snapshot after training
        if o["snapshot"]:
            try:
                from shutil import copyfile
                # Snapshot the current file backing the URI we ended up using
                if uri.startswith("sqlite:///"):
                    src = Path(uri.replace("sqlite:///", "", 1))
                    if src.exists():
                        copyfile(src, good_path)
                        self.stdout.write(self.style.SUCCESS("Snapshot saved to data/db_good.sqlite3"))
                    else:
                        self.stdout.write(self.style.WARNING("Current DB file not found; snapshot skipped."))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Snapshot failed: {e}"))

        # Chat loop
        self.stdout.write(self.style.NOTICE("Type 'exit' or 'quit' to leave."))
        try:
            while True:
                msg = input("user: ").strip()
                if msg.lower() in {"exit", "quit"}:
                    break
                if not msg:
                    continue
                print("bot:", bot.get_response(msg))
        except KeyboardInterrupt:
            print("\nGoodbye!")

    # ---------- training helpers ----------
    def _train_min(self, bot):
        self.stdout.write(self.style.WARNING("Training (greetings + conversations + custom)…"))
        corpus = ChatterBotCorpusTrainer(bot)
        corpus.train(
            "chatterbot.corpus.english.greetings",
            "chatterbot.corpus.english.conversations",
            "chatterbot.corpus.english.ai",
            "chatterbot.corpus.english.botprofile",
        )

        pairs = [
            # small-talk
            "Hello", "Hi there!",
            "Hi", "Hello! How's your day?",
            "Good morning", "Good morning! ☀️",
            "Good afternoon", "Good afternoon! How can I help?",
            "Good evening", "Good evening!",
            "How are you?", "I'm good! How are you?",
            "Thanks", "You're welcome!",
            "Haha", "😄",
            "I don't understand.", "No worries—want me to explain another way?",
            # identity
            "Who are you?", "I'm a small demo bot built with ChatterBot.",
            "What can you do?", "Chat about simple topics and small talk.",
            # interests
            "Do you like cats?", "I love cats. Do you have any?",
            "Cats", "Cats are awesome! Do you have a favorite breed?",
            "Do you like hats?", "Sometimes! Do you?",
            # preferences
            "What's your favorite color?", "I like green—what about you?",
            "Green", "Green is calming. Nature vibes!",
        ]
        ListTrainer(bot).train(pairs)
        self.stdout.write(self.style.SUCCESS("Training complete."))

    def _train_full(self, bot):
        self.stdout.write(self.style.WARNING("Training full English corpus… (this can take a while)"))
        ChatterBotCorpusTrainer(bot).train("chatterbot.corpus.english")
        self.stdout.write(self.style.SUCCESS("Full training complete."))
