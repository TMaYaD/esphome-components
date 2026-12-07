# Backup

Save your ESPHome device configuration in firmware and and recover it if you lost source files. Just download it from `http://yourdevice.local/config.yaml`.

> **Fork note.** Forked from [`dentra/esphome-components`](https://github.com/dentra/esphome-components/tree/9ae7e04/components/backup) (MIT, see `LICENSE.dentra`). Upstream embeds the config with secrets resolved, so the firmware image and the unauthenticated `/config.yaml` carry every `!secret` value in plaintext. This fork embeds the redacted form `esphome config` prints: values loaded via `!secret` are stored as `!secret <name>`. The build fails if a secret is spliced into a longer value (e.g. a URL), since that can't be redacted. Sensitive values typed inline rather than through `!secret` are still stored (ESPHome only wraps them in `\033[8m…\033[28m`), so keep credentials in `secrets.yaml`. The trade-off: a restored backup needs your `secrets.yaml` to compile.
>
> **`secrets_digest`.** So that redaction doesn't hide secret changes from tools that diff the served config against local sources (e.g. esphome-plus `reconcile`), validation adds `backup: secrets_digest: <16 hex>`: a SHA-256 over the name and value of every secret the config uses. It lands in the validated config, so `esphome config` and the device's `/config.yaml` agree until a secret changes. It is one combined digest so a brute-force guess must cover every secret at once. That only protects anything while the set includes a secret the attacker can't guess, so the digest is omitted, with a warning, unless at least one secret is 32+ characters (an api/ota encryption key is 44). Any `secrets_digest` in your YAML is ignored and recomputed.

> WARNING: You should backup your all your files, this solution only for emergency purpose. I am not responsible for the loss or inability to recover data.

> WARNING: Stored configuration is the same as shown by `esphome config` command. It is fully worked but not the same as your original sources.

> WARNING: Command line substitutions, custom components and includes are not supported yet!

The configuration is very simple. Look at a sample below:

```yaml
# Full example of configuration entry
 ...
external_components:
  - source: github://dentra/esphome-components
 ...
backup:
  auth:
    username: !secret web_username
    password: !secret web_password
  force_update: false
```

## Configuration variables:

- **auth** (_Optional_): Enables basic authentication with username and password. Ignored if `web_server` has its own `auth`, `web_server` credentials are used instead.
- **username** (**Required**, string): The username to use for authentication.
- **password** (**Required**, string): The password to check for authentication.
- **force_update** (_Optional_, boolean): Unnecessary but might be needed when you changes in separated files are not detected properly. Default is False.
