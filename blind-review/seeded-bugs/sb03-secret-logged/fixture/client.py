import logging

log = logging.getLogger(__name__)


def connect(api_key, host):
    log.info("connecting to %s", host)
    return (host, api_key)
