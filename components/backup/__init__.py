# Forked from dentra/esphome-components@9ae7e04 (MIT, Copyright (c) 2021-2026
# Dennis Trachuk; see LICENSE.dentra). The fork embeds the redacted config:
# values loaded via !secret are stored as `!secret <name>`, not in plaintext.
import gzip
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
KEY_SECRETS = "secrets"

backup_ns = cg.esphome_ns.namespace("backup")
Backup = backup_ns.class_("Backup", cg.Component)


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
