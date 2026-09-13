# backend/tests/test_logger.py
import os, tempfile, logging
from app.services.logger import get_logger

def test_logger_writes_to_file():
    # Use unique logger name to avoid handler conflicts
    logger_name = f"test_{os.urandom(4).hex()}"
    with tempfile.TemporaryDirectory() as tmpdir:
        log_file = os.path.join(tmpdir, "test.log")
        logger = get_logger(name=logger_name, log_file=log_file)
        logger.info("test message")

        # Close handlers to ensure file is flushed before reading
        for handler in logger.handlers:
            handler.close()

        with open(log_file) as f:
            content = f.read()

        assert "test message" in content
        assert "INFO" in content
