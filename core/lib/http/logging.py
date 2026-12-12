"""Keep request credentials and OAuth continuation data out of HTTP logs."""

import logging


class _RequestLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if (
            record.name == "guard_core" and "Headers:" in record.getMessage()
        ) or (
            record.name == "root"
            and record.getMessage().startswith("Potential attack detected from")
        ):
            # Guard includes raw headers, URLs and offending values in these events.
            record.msg = "Guard request event (sensitive request details omitted)"
            record.args = ()
        elif (
            record.name == "uvicorn.access"
            and isinstance(record.args, tuple)
            and len(record.args) == 5
        ):
            client, method, path, version, status = record.args
            record.args = (client, method, str(path).partition("?")[0], version, status)
        return True


def install_request_log_filters() -> None:
    for name in ("guard_core", "", "uvicorn.access"):
        logger = logging.getLogger(name)
        if not any(isinstance(item, _RequestLogFilter) for item in logger.filters):
            logger.addFilter(_RequestLogFilter())
