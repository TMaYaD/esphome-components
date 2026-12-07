# Forked from dentra/esphome-components@9ae7e04 (MIT, Copyright (c) 2021-2026
# Dennis Trachuk; see LICENSE.dentra). The fork embeds the redacted config:
# values loaded via !secret are stored as `!secret <name>`, not in plaintext.
import gzip
import hashlib
import json
import logging
from copy import deepcopy

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import yaml_util
from esphome.components import web_server_base
from esphome.components.web_server_base import CONF_WEB_SERVER_BASE_ID
from esphome.config import strip_default_ids
from esphome.const import (
    CONF_AUTH,
    CONF_ID,
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_WEB_SERVER,
)
from esphome.core import CORE, EsphomeError, coroutine_with_priority
from esphome.yaml_util import dump

_LOGGER = logging.getLogger(__name__)

CODEOWNERS = ["@tmayad"]
AUTO_LOAD = ["web_server_base"]

CONF_BACKUP = "backup"
CONF_SECRETS_DIGEST = "secrets_digest"
KEY_SECRETS = "secrets"

# The digest is served unauthenticated, and whoever can fetch it is on the LAN
# and likely knows the WiFi secrets already. It resists brute force only
# because guesses must cover every secret at once, including a high-entropy
# one: an api/ota noise key is 44 chars, a human password isn't.
MIN_STRONG_SECRET_LEN = 32

backup_ns = cg.esphome_ns.namespace("backup")
Backup = backup_ns.class_("Backup", cg.Component)


def _secrets_digest(secrets):
    """Digest of every secret this config uses (value -> name map), or None."""
    if not secrets:
        return None
    if not any(len(value) >= MIN_STRONG_SECRET_LEN for value in secrets):
        _LOGGER.warning(
            "backup: no secret is %d+ chars, so %s could be brute-forced; "
            "omitting it (secret changes won't show when reconciling this device)",
            MIN_STRONG_SECRET_LEN,
            CONF_SECRETS_DIGEST,
        )
        return None
    # Names are included, so pointing a field at a different secret counts as
    # a change; JSON keeps the encoding unambiguous ("ab"+"c" != "a"+"bc")
    by_name = sorted((name, value) for value, name in secrets.items())
    payload = json.dumps(by_name, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _capture_secrets(config):
    # esphome only knows which values came from !secret (value -> secret name)
    # while the YAML it just loaded is current; a later load_yaml() or
    # dump(show_secrets=True) clears that map. Validation runs right after the
    # load, so snapshot it here for to_code().
    secrets = getattr(yaml_util, "_SECRET_VALUES", None)
    if secrets is None:
        raise cv.Invalid(
            "backup: this ESPHome version no longer exposes the secret map, so "
            "the embedded config can't be redacted; refusing to embed it"
        )
    CORE.data.setdefault(CONF_BACKUP, {})[KEY_SECRETS] = dict(secrets)

    # Stored in the validated config, not just the embedded copy, so anything
    # that validates the local config (`esphome config`, esphome-plus
    # reconcile) sees the same digest the device serves.
    digest = _secrets_digest(secrets)
    if digest is None:
        config.pop(CONF_SECRETS_DIGEST, None)
    else:
        config[CONF_SECRETS_DIGEST] = digest
    return config


CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(Backup),
            cv.GenerateID(CONF_WEB_SERVER_BASE_ID): cv.use_id(
                web_server_base.WebServerBase
            ),
            cv.Optional(CONF_AUTH): cv.Schema(
                {
                    cv.Required(CONF_USERNAME): cv.string_strict,
                    cv.Required(CONF_PASSWORD): cv.string_strict,
                }
            ),
            # Accepted only so a config restored from a backup validates;
            # always recomputed from the current secrets.
            cv.Optional(CONF_SECRETS_DIGEST): cv.string,
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _capture_secrets,
)


def _dump_config():
    secrets = CORE.data[CONF_BACKUP][KEY_SECRETS]
    # Restore in case something cleared the map between validation and codegen
    yaml_util._SECRET_VALUES.update(secrets)  # pylint: disable=protected-access

    cfg = strip_default_ids(deepcopy(CORE.config))
    # show_secrets=False: secret values render as `!secret <name>`, matching
    # what `esphome config` prints. Only whole values are redacted, so a secret
    # spliced into a longer string (e.g. a URL) would still leak; fail closed.
    text = dump(cfg)
    leaked = sorted({name for value, name in secrets.items() if value and value in text})
    if leaked:
        raise EsphomeError(
            "backup: refusing to embed the config, these secrets would be stored "
            f"in plaintext (used inside a longer value?): {', '.join(leaked)}"
        )
    return text


@coroutine_with_priority(40.0)
async def to_code(config):
    paren = await cg.get_variable(config[CONF_WEB_SERVER_BASE_ID])

    var = cg.new_Pvariable(config[CONF_ID], paren)
    await cg.register_component(var, config)

    if CONF_AUTH in config and CONF_AUTH in CORE.config.get(CONF_WEB_SERVER, {}):
        _LOGGER.warning(
            "backup.auth can't be used together with web_server.auth, web_server.auth will be used"
        )
    elif CONF_AUTH in config:
        cg.add_define("USE_WEBSERVER_AUTH")
        username = config[CONF_AUTH][CONF_USERNAME]
        if username:
            cg.add(var.set_username(username))
            password = config[CONF_AUTH][CONF_PASSWORD]
            if password:
                cg.add(var.set_password(password))

    tx_config = _dump_config()
    gz_config = gzip.compress(tx_config.encode("utf-8"))
    arr_size = len(gz_config)
    arr_data = ", ".join(f"0x{x:02x}" for x in gz_config)

    cg.add_global(
        cg.RawExpression(
            f"const uint8_t ESPHOME_BACKUP_DATA[{arr_size}] PROGMEM = {{{arr_data}}}"
        )
    )
    cg.add_global(cg.RawExpression(f"const size_t ESPHOME_BACKUP_SIZE = {arr_size}"))

    _LOGGER.info("Backup config will take: %u bytes", arr_size)
