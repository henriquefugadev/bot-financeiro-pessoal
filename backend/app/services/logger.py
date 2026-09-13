# backend/app/services/logger.py
import logging, os
from pathlib import Path

def get_logger(name: str = "bot", log_file: str = None) -> logging.Logger:
    if log_file is None:
        log_file = os.environ.get("LOG_FILE", "logs/bot.log")

    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    # When a custom log_file is passed, always create fresh handlers
    # to avoid reusing handlers from previous logger instances
    if log_file != os.environ.get("LOG_FILE", "logs/bot.log"):
        # Clear existing handlers for custom log files
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)

    if not logger.handlers:
        # For serverless (Vercel), log to stdout when LOG_TO_STDOUT is set
        if os.environ.get("LOG_TO_STDOUT"):
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            ))
        else:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(log_file)
            handler.setFormatter(logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            ))
        logger.addHandler(handler)

    return logger
