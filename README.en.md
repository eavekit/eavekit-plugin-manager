<img src="docs/banner.svg" width="100%" alt="Plugin Manager: if an install goes wrong, it rolls itself back">

# Plugin Manager

[简体中文](README.md) | English

[![Version](https://img.shields.io/github/v/release/eavekit/eavekit-plugin-manager?label=Version)](https://github.com/eavekit/eavekit-plugin-manager/releases/latest)
[![Tests](https://img.shields.io/github/actions/workflow/status/eavekit/eavekit-plugin-manager/check.yml?event=pull_request&label=Tests)](https://github.com/eavekit/eavekit-plugin-manager/actions/workflows/check.yml)
[![Framework](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-manager%2Fmain%2Fpyproject.toml&search=eavekit%3E%3D%28%5B0-9.%5D%2B%29&replace=%E2%89%A5%20$1&label=Framework&color=blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-manager%2Fmain%2Fpyproject.toml&label=Python)](https://www.python.org/downloads/)
[![License](https://img.shields.io/github/license/eavekit/eavekit-plugin-manager?label=License)](LICENSE)

Install, update, disable and uninstall plugins, with automatic rollback if something fails.

## What it does

- Shows installed plugins, their versions, whether they're enabled, and which plugins use them.
- Enables and disables plugins right away, with no restart. Data is kept. If other plugins depend on the one you're disabling, they're listed first and disabled with it once you confirm.
- Installs, updates and uninstalls plugins: you confirm with a passkey, a backup is made automatically, and the admin panel is unavailable for only a few seconds. A dialog shows the current step.
- Rolls back automatically if the service can't start or a database upgrade fails. If tables were changed, the database is restored too.
- Before an update, lists what changed in every version you're skipping over.
- Puts required plugins on the same install plan. You confirm once, and the whole group succeeds or rolls back together.
- Skips plugins that fail. The others keep running, and the page shows which ones didn't start and why.
- Market: see descriptions, tags, screenshots, what's new, capabilities and dependencies. Filter by tag, interface language and source, and search in Chinese or English.
- Comes with the official source, turned on by default, with no address or public key to fill in. You can turn it off or replace it.
- Add, disable and remove sources in the admin panel, or install by pasting a command or link. Before you install another author's plugin for the first time, you check the key fingerprint and trust the author. You can stop trusting them at any time.
- Shows the author and source code address of each plugin. Plugins listed in the official source are marked “Reviewed”.
- Downloads files hosted on GitHub through mirrors. The fastest route is chosen automatically, or you can pick one.
- Updates the EaveKit framework and Plugin Manager itself, and first lists the plugins that would stop working.

It doesn't replace the database or operating system components, swap code without a restart, install other Python packages for plugins, or manage the versions of plugins in the site's own list.

## Install and turn on

```bash
pip install vendor/*.whl
```

### Only enable and disable plugins

Replace `Kit` with `LiveKit` and add Plugin Manager to the list:

```python
kit = LiveKit(Site(), [Manager(), Notes()])
```

### Install plugins from the admin panel

Once installed, a plugin can run code on the server and read all its data. That's why this is off by default, and we don't recommend it for sites with several users.

1. Write a module for your site with the five functions below. For an example you can run, see [examples/mysite.py](examples/mysite.py).

   | Function | What it does |
   |---|---|
   | `make_kit(plugins, folder)` | Returns `LiveKit(Site(), [Manager(folder, fixed=("login",)), other built-in plugins, *plugins])`. `fixed` lists plugins you couldn't get into the admin panel without. They can't be disabled or uninstalled. Write it as `{"login": "You can't sign in to the admin panel without it"}` to show the reason on the page. All other built-in plugins can be uninstalled in the admin panel |
   | `make_app(kit)` | Returns the ASGI app. Call `kit.start()` and `kit.stop()` on startup and shutdown as usual |
   | `owner_engine()` | The database account that can change table structure. Only the installer process calls it |
   | `backup()` | Backs up the whole database and returns an ID. For PostgreSQL, see [examples/postgres.py](examples/postgres.py) |
   | `restore(id)` | Restores that backup. Tables added since then must be dropped too |

   These three are optional:

   - `forget(kit, name)`: when you uninstall with “Also delete its data”, Plugin Manager deletes the plugin's tables, upgrade records and switches. Only the site knows where files and settings are, so `forget` deletes those.
   - `live_backup = True`: says that `backup()` can run while the service is up, as with `pg_dump`. Updates that only add tables and columns are then backed up and upgraded before the switch, so the service is interrupted only during the switch.
   - `run_child(what, number)`: compatibility checks and database upgrades have to import the plugins' code. If you provide this function, it runs them, for example in a container with no network that can't read the backups. Inside, run `python .../eavekit_manager/boot.py what SITE_MODULE FOLDER number`, and return the same thing as `subprocess.run`. Mount the folder where plugins keep their files and make it writable, because the check writes a file there and deletes it.

2. To use other sources, write a configuration file. If you only use the built-in official source, skip this and leave out `--config` at startup. Only the installer process reads this file. The sources in it can be disabled in the admin panel, but not changed or removed:

   ```toml
   official = true               # Use the built-in official source. Defaults to true. Write false to not use it at all
   lines = "https://www.example.com/dl/lines.json"   # Route list with the available GitHub mirrors. Optional, a built-in list is used by default

   [[source]]
   name = "ours"                 # Internal name. Don't change it later. Write main to replace the built-in official source
   title = "Our source"          # Name shown on the page, optional
   url = "file:///srv/plugins"   # Or an address that starts with https://
   key = "the source's public key"
   ```

3. Start it in one of these ways, in place of your original `uvicorn` command:

   ```bash
   # One machine, one container: installer and service share the container, so the service can also read the account that can change tables
   python -m eavekit_manager run FOLDER SITE_MODULE --config sources.toml --port 8000

   # Two containers, which is safer
   python -m eavekit_manager install FOLDER SITE_MODULE --config sources.toml
   python -m eavekit_manager serve   FOLDER SITE_MODULE --host 0.0.0.0 --port 8000
   ```

With two containers, put `FOLDER` on a shared volume and back it up together with the database. Mount it read-only in the container that runs `serve`, with only `ask/` writable. Use the same image for both, and set both to restart automatically when they stop.

Sources and authors added in the admin panel are saved in `FOLDER/sources.json`, which only the installer process can write. The framework and Plugin Manager itself are updated only from the built-in official source and the sources in the configuration file.

At most 30 operations are carried out per hour. After that, requests are refused and you're told when to try again. To change the limit, write `an_hour = 60` in the configuration file. Every operation makes a backup, so keep an eye on disk space. An operation that hasn't started within 5 minutes of being confirmed is cancelled and has to be confirmed again.

To stop using it, remove it from the list and change `LiveKit` back to `Kit`. Plugins installed from the admin panel are no longer loaded, and their data is kept. To keep using one, add it to the site's list.

### Security boundaries

The official source is signed by an automated workflow on GitHub. Anyone who can change `eavekit/awesome-eavekit` or the official plugin repositories can make a new version appear here, but can't install it for an administrator. If you don't want to rely on it, write `official = false` and use a source you sign yourself.

Passkeys are verified by the web application. If the web application is compromised, the attacker can submit operations without a passkey: install, downgrade or uninstall signed plugins from your sources, or add a new source, trust a new author and then install plugins signed by them. Unsigned plugins can't be installed. Every request is written to the activity log, but a compromised web application might not write it. With `run`, the installer and the service are together, so an attacker can also directly change plugin code, the source configuration and database tables. To lower the risk, use two containers.

## Dependencies

- Required: the site provides `step_up`, which verifies your identity again before installing, updating and uninstalling.
- For other plugins: shows the number of plugins that didn't start in `menu.badge`, and reports installations that failed and were rolled back in the last day in `monitor.checks`.
- Python packages: cryptography to check signatures, packaging to compare versions, and uvicorn to start the service.
- External services: the installer process connects to the sources you've added. If it can't connect, the admin panel works as usual and just doesn't show new versions. The admin panel itself makes no outside connections.
- Front-end pages are loaded from `/manager/files/`. Login has to use cookies, because browsers can't send other credentials when they load modules.

## Settings

None.

## Permissions

| Key | What it allows | Suggested for |
|---|---|---|
| `manager:use` | View, enable and disable plugins | Administrators |
| `manager:install` | Install, update and uninstall plugins. Also needs `manager:use` | The site owner only |

## API

“Both permissions” means `manager:use` and `manager:install`.

| Route | Who can call it | What it does |
|---|---|---|
| `GET /manager/menu` | Anyone signed in | Returns the enabled plugins and the addresses their pages load from |
| `GET /manager` | `manager:use` | Returns installed plugins, plugins that didn't start and why, what uses them, and the result of the last installation |
| `GET /manager/available` | `manager:use` | Returns the plugins in each source and whether they can be installed, capability names, the state of sources and trusted authors, the route used for GitHub, and `credits`, the authors and source code addresses of installed plugins |
| `GET /manager/shots/{name}` | `manager:use` | Screenshots in Market. Can be cached for a long time |
| `POST /manager/refresh` | `manager:use` | Refreshes the sources right away |
| `POST /manager/plan` | Both permissions | Works out an install plan. Send `name`, `version` and `source`. Add `force` to force the installation. Put other plugins to install with it in `more`, each with the same three fields, up to 20 in total. This only calculates and installs nothing. Returns `id`. If the author isn't trusted, the result is `refused`, and `author` holds the author and source code address given by the plugin, plus the public key and its fingerprint |
| `GET /manager/plan` | Both permissions | The last plan worked out. It's valid only if `id` matches the one you submitted. `state` is `ready` or `refused` |
| `POST /manager/install` | Both permissions | Installs according to the plan. Send `plan`, the plan's `id`. Returns 428 if you haven't verified your identity again, and 409 if an earlier operation hasn't finished or the plan isn't the latest. Returns `id`. When it's done, `last.id` in `GET /manager` is the same |
| `POST /manager/link` | Both permissions | `url` is an install command or a link that starts with `https://`. Finds the version to install, checks its signature, then works out a plan as `POST /manager/plan` does. The plan also has the signer `by` and the capabilities used `able`, and for commands, the required plugins `depends`. If the source hasn't been added yet, `author` also has `plugin`, the source to add `shop`, the old source to remove first `drop`, the key fingerprints trusted before `was`, and whether the author is already trusted `known` |
| `POST /manager/sources` | Both permissions | Adds a source. Send `name`, `url` and `key`. The author isn't trusted automatically. This route and the next two kinds require you to verify your identity again and return the same as an installation. The service isn't interrupted |
| `POST /manager/sources/{name}/{turn}` | Both permissions | `turn` is `on` to enable, `off` to disable or `remove` to remove. Sources in the configuration file can't be removed |
| `POST /manager/authors` | Both permissions | Trusts an author. Send `name` and `key` |
| `POST /manager/authors/{mark}/remove` | Both permissions | Stops trusting an author. `mark` is the key fingerprint. Installed plugins keep running but can't be installed or updated anymore |
| `POST /manager/line` | Both permissions | Chooses the GitHub route. Send `mirror`: `auto` for automatic, `direct` for a direct connection, or a mirror's ID. No identity check needed. Returns the same as an installation |
| `POST /manager/line/test` | Both permissions | Tests every route from the server. No identity check needed |
| `POST /manager/{name}/remove` | Both permissions | Uninstalls and keeps the data. You have to verify your identity again. Built-in plugins can be uninstalled too, except those in `fixed` or marked `essential`. `also` lists plugins to remove with it, which can only be ones that were installed as dependencies and that nothing uses now. `purge` also deletes the data, which can't be undone |
| `POST /manager/{name}/bring` | Both permissions | Reinstalls a built-in plugin you uninstalled, together with the built-in plugins it requires. You have to verify your identity again |
| `POST /manager/{name}/on` | `manager:use` | Enables a plugin |
| `POST /manager/{name}/off` | `manager:use` | Disables a plugin. You have to verify your identity again. If other plugins require it, list the ones to disable with it in `also`. This must match the plugin's `along` in `GET /manager`, otherwise 409 is returned and nothing changes. Returns 422 if it's in `fixed` or if a plugin that the admin panel needs depends on it |
| `GET /manager/files/{name}/{folder}/{path:path}` | Anyone signed in | A plugin's front-end files. Can be cached for a long time |

Values of `last.state`: `working` is in progress. `done` is finished. `refused` means it wasn't carried out, and `why` is the reason. `failed` means it failed, `back` says whether it was rolled back, and `restored` says whether the database was restored.

## Tables

| Table | What it stores | Personal data |
|---|---|---|
| `manager_switches` | Disabled plugins | No |

Installed plugins and their versions are saved in `FOLDER`, not in the database.

## Disable and remove

You can't disable Plugin Manager from its own page. The table is kept after you remove it from the list, and when you install it again, plugins that were disabled are still disabled. If you no longer need it, back up first, then drop the `manager_switches` table and delete `FOLDER`.

## Front end

The ready-made page is in `page.js` and `page.css`, and its colors follow the site. The page loads `page.css` by itself, so the site doesn't need to include it. If you already do, you can leave it. For how to use it, see [examples/shell.js](examples/shell.js):

```js
import { checkPlugin, createKit } from 'eavekit-web'
import { loadPlugins, managerPlugin } from 'eavekit-manager-web'
import { createPage } from 'eavekit-manager-web/page.js'

const page = createPage(host, { base: '/api', changed: reload })   // host.verify(action) asks the user to verify their identity and returns true on success
const { plugins, failed } = await loadPlugins(host, { base: '/api', check: checkPlugin })
const kit = createKit({ host, plugins: [managerPlugin({ blocks: [{ id: 'all', path: '/plugins', title: '插件', label: () => host.lang === 'en' ? 'Plugins' : '插件', component: page, fits: ['page'] }] }), ...plugins] })
```

- The site has to provide the addresses of `vue`, `eavekit-web` and `eavekit-web/i18n.js` in an import map. Allow it in your content security policy by hash, so you don't have to allow inline scripts.
- The interface is available in Simplified Chinese and English and follows `host.lang`. To turn on English for your site, add `en` to `Host.languages` and send `Accept-Language` with every front-end request. Without this, the page is in Chinese. The page reloads its data when the language changes. Plugins' “What's new” text is only in Chinese.
- `base` is the prefix your site adds to its routes. Leave it out if there isn't one. Both places must be the same.
- If screenshots are stored elsewhere, pass `shot: name => address` to `createPage`.
- If your site has a settings form for plugins, pass `settable: name => true or false` (whether there are settings to view, called every time the page renders) and `settings: name => {}` (opens the form). The “Settings” button appears only if you pass both. After installing or uninstalling, `changed` is called first, so load the settings again there.

## Install plans, dependencies and forced installation

When you select install, the installer process first works out an install plan. Missing dependencies are installed with the plugin and ones that are too old are updated with it, listed in order with the reason. This plan is what you confirm with your passkey. It's worked out again just before it's carried out, and if it differs from what you confirmed, everything stops.

- Dependencies are matched only by project name, not by capability. If several sources offer the same project, choose a source in the configuration file:

  ```toml
  [prefer]
  "eavekit/eavekit-plugin-mail" = "main"
  ```

- If the site uses `Kit(..., replace=...)` to name a replacement project, the replacement is installed. It must provide the original project's capabilities.
- Installing a plugin never downgrades other plugins and never touches the ones in the site's list. If it would affect another plugin, it stops and tells you which one.
- Optional dependencies are only suggested, not installed automatically.
- Forced installation ignores only the version ranges for the protocol, the framework and the plugin's own dependencies. It doesn't ignore missing packages, invalid signatures or effects on other plugins. The page keeps showing a note afterwards. When the version of the plugin or framework changes, it no longer applies and you have to confirm again.

A service started by Plugin Manager skips plugins that can't start, and the others keep running. If a plugin in the group you just installed doesn't start, or a plugin that worked before is affected, the service isn't opened and the whole group is rolled back. Plugins marked `essential = True` and the ones they require can't be skipped: a rollback is tried first, and if that isn't possible, only “The admin panel is temporarily unavailable” is shown and the log says how to fix it.

## Sources and links

- **Official source**: its internal name is `main` and it comes from `eavekit/awesome-eavekit`. It lists the public official plugins, the framework and Plugin Manager. It's updated automatically when a plugin releases a new version, and the list is signed again before it expires. The address and public keys are in `eavekit_manager/official.py`. If there are no public keys, there's no official source.
  - To use another address, write a source named `main` in the configuration file. Plugins already installed from `main` are then updated from the new address.
  - If it and another source in the configuration file both offer the same plugin, the one in the configuration file is used. To use the official source instead, write `"main"` under `[prefer]`.
  - The main address is GitHub Pages. If it can't be reached, the same files in the repository are used, through the routes described below. The signature is the same in both places.
  - If both are slow or can't be reached, the mirror on the official website is used. See Routes below.
  - There are two public keys in order, and the second is a spare. Once a list signed with the second key arrives, the first is no longer valid, and this is recorded in `FOLDER/official.json`.
- **Add a source**: you need a name, an `https://` address and the public key from the author. You can also paste the source details given by the author or the website to fill in all three. The signatures of both the list and the packages are checked, and anything that doesn't match isn't shown or installed. Once added, you can see the plugins in it, but that doesn't mean you trust the author.
- **Disable and remove**: installed plugins aren't affected. You just don't see new versions. If a public key has leaked, disabling the source isn't enough, because links signed with that key can still be installed. If you added it in the admin panel, stop trusting the author. If it's in the configuration file, delete it from there.
- **Install commands**: paste one at the bottom of “Market”. It's only matched against a format and is never run as a system command. Case doesn't matter, you can leave out `eavekit install`, and you can add `@version` at the end. Without it, the latest version is installed. The full repository name is always shown when you confirm.

  | Command | What it installs |
  |---|---|
  | `eavekit install drive` | An official plugin. `eavekit/drive`, `eavekit/eavekit-plugin-drive` and the full GitHub address do the same |
  | `eavekit install OWNER/REPO` | Another author's plugin. If that repository doesn't exist, `OWNER/eavekit-plugin-REPO` is tried |

  - Official plugins are looked up only in the official source and the sources in the configuration file. If they aren't found you get an error, and the GitHub repository isn't read.
  - For other authors' plugins, `eavekit-plugin.json` is read from the root of the repository's default branch. It gives the address and public key of the source. For the format, see [Submit a plugin](https://github.com/eavekit/awesome-eavekit/blob/main/docs/en/submit.md). Plugins that don't give a source can't be installed.
  - This file isn't signed, so it's only read directly from GitHub's own addresses, never through a mirror. If GitHub can't be reached, add the source by hand in “Sources”.
  - On the first install, the plugin, version, author, repository and key fingerprint are shown. Once you confirm and verify your identity, the source is added and the author trusted, and then you confirm the installation. If the public key differs from the one you trusted before, you're clearly told. If the plugin is already installed, uninstall it before you switch to a version signed with the new key.
- **Key fingerprint**: the SHA-256 of the public key's base64 text in UTF-8, using the first 16 hexadecimal digits with a `-` after every 4.
- **Paste a link**: it can be the address of an `.eave` file, with a signature of the same name plus `.sig` in the same place. It can also be a GitHub repository or release page with exactly one `.eave` and its `.sig`. The repository must be public.
- **Trust an author**: the first time you install a plugin by an author, the page shows their GitHub username, source and key fingerprint. Check the fingerprint with the author, confirm with your passkey that you trust them, then continue. Anything unsigned is never installed, and this can't be skipped.
  - You trust the public key, not the username. You aren't asked again about other plugins and updates signed with the same key, but you still confirm each installation. If the key changes, you have to trust it again.
  - A source has only one signing key. The built-in official source and the sources in the configuration file are trusted by default.
  - You can see trusted authors and stop trusting them in “Sources”. After that, you can't install or update their plugins. Installed ones keep running, and the page shows a note so that an administrator can decide whether to disable them.
- **Author and code**: shown in the plugin list, Market and the install plan. These are only links, and GitHub isn't contacted. For plugins in the official source, the signed list is what counts. Other plugins fill this in themselves and the page says so. If they don't, it shows “not stated”.
- **Reviewed**: shown only for plugins signed with the official source's public key. Plugins and other sources can't add it themselves. It means the plugin was checked when it was listed, not that it's free of problems. Other plugins have no label. On the first install, you're told that the plugin can read and change all of the site's data and asked to trust the author first.
- **Later updates**: for plugins installed from GitHub, the latest release of the same repository is checked. It counts as a new version only if the name and signer haven't changed. For plugins installed from a file address, paste the link again to update.
- **Change of signer**: plugins installed from a link or from a source added in the admin panel accept updates only from the original signer. To change signers, uninstall first.
- If several sources offer the same project and there's no `[prefer]`, disable one of them before you install.

### Routes

A source is where the files originally are. A mirror only passes them on. Only GitHub has mirrors. Everything else uses a direct connection.

- The available mirrors are in the route list. If the configuration file has `lines`, the list is fetched every six hours. If that fails, the last list or the built-in one is used. The list contains nothing that gets installed, so if it's tampered with, the worst that happens is failed downloads.
- In automatic mode, a small part is downloaded over each route first and the fastest is chosen. The result is kept for a day. If a route can't connect, returns wrong content or stays below 20 KB per second, the next one is used.
- If you choose a route by hand, only that one is used. If it can't connect, you're told so, and it doesn't switch.
- Mirrors are run by third parties and don't need to be trusted. The file size and SHA-256 come directly from GitHub. Once they match, the signature is checked too. Older releases have no SHA-256, so they're only downloaded directly.
- The website mirror `https://www.muyangplus.top/eavekit/source` only offers the official source's files. They're the same as on GitHub, and the same signature and SHA-256 are checked. The download order is GitHub Pages, GitHub routes that are fast enough, the website mirror, then routes that are slower or have just failed. The mirror is asked for the list only when GitHub Pages can't be reached. If it isn't available it's skipped and isn't preferred again for an hour. This doesn't affect checking for updates or installing.
- A mirror can see your server's IP address and which files it downloads, and nothing else. If you don't want that, choose the direct connection.
- For a source added in the admin panel with an address on GitHub, packages and screenshots also use these routes. The list is fetched directly first, because a mirror might return an old list that still has a valid signature. Only if that fails are several mirrors asked and the newest list used. You may then see new versions later. Sources in the configuration file don't use mirrors.

Addresses entered in the admin panel can only use `https` on port 443. If any of the resolved addresses is on an internal network, no connection is made. At most three redirects are followed, and each one is checked again. File size is limited, and each request takes at most a minute.

## Update the framework

When a source has a new framework version, the “EaveKit Framework” row shows an update. The install plan tells you:

- Plugins that don't support the new framework yet stop working after the update. Their data doesn't change, and they work again once the plugin releases a supported version and you update to it.
- Plugins with a matching new version are updated together.
- Plugins that don't say whether they're supported are listed separately. If one of them can't start after the update, the whole group is rolled back, the framework isn't changed, and the page shows which plugin it was. If a plugin never starts, uninstall it before you update the framework.
- If a built-in plugin or one that can't be disabled, such as Login or Safeguards, doesn't support the new framework, the update isn't allowed and you're told which plugin it is.

The image includes one copy of the framework. The one updated from the admin panel is in `FOLDER`. Only the public service uses the updated framework. The supervisor and installer processes always use the built-in one, so a failed update can still be rolled back. The two copies may differ only in the last part of the version number. For example, with `0.1.12` built in, you can update to a higher `0.1.x` from the admin panel, but not to `0.2`, which needs a new image. When the framework in the image is updated, the copy updated from the admin panel is turned off automatically.

### Go back to an old image

Plugin Manager before 0.3 doesn't recognize a framework updated from the admin panel, so if you go straight back to an old image, the admin panel won't open. Stop the service, run this once with the current image, then change images:

```bash
python -m eavekit_manager built-in FOLDER
```

The command removes only the framework and Plugin Manager updated from the admin panel and goes back to the versions built into the image. Other plugins and data aren't affected. If nothing was updated it does nothing, so you can put it in a rollback script. If the exit code is 0, go ahead and change images. If it isn't, follow the message: the installer process is still running, or the last version change didn't finish. Run it with an account that can write to `FOLDER`. After the change, plugins that only support the new framework stop working.

If the service can't be assembled at startup while using a framework or Plugin Manager updated from the admin panel, for example because part of the disk is damaged, it tries again with the built-in versions.

Plugin Manager itself is updated in the same way. The ready-made page `page.js` is built with your site, so updating from the admin panel doesn't replace it. Old and new versions within the same minor version work together.

## Publish plugins

Do this on your own computer, not on the server:

```bash
python -m eavekit_manager new-key ~/.config/eave.key                                          # Only once
python -m eavekit_manager pack PLUGIN.whl plugins/ --web PLUGIN_FRONTEND.tgz --notes CHANGELOG.md   # The two packages built for the release, and the changelog in the repository
python -m eavekit_manager pack FRAMEWORK.whl plugins/ --notes FRAMEWORK_CHANGELOG.md            # With the framework added, the admin panel can update it
python -m eavekit_manager publish plugins/ ~/.config/eave.key                                 # Create the list and sign it
```

Then upload the whole `plugins/` folder to the source's address. The list expires after 90 days, so sign it again before then. The content of a published version can't be changed.

“What's new” in the admin panel comes from that version's section in `CHANGELOG.md`. Plugins that describe their changes under “升级记录” (upgrade notes) in `README.md` can leave out `--notes`.

### All in one step

Write a list file with one repository per line, such as [examples/shelf.txt](examples/shelf.txt). The command below uses `gh` to get the latest release and changelog of each repository, then packs them, creates the list and signs it. For private repositories, run `gh auth login` first.

```bash
python -m eavekit_manager shelf shelf.txt plugins/ ~/.config/eave.key
```

If the project declared in a package doesn't match its repository, or a package uses another plugin's name, the whole batch stops. Before signing, every plugin that hasn't been signed yet is listed with its name, version, repository and SHA-256. Check them and enter `yes` to sign. If any step fails, the source stays as it was. Keep the private key only on your own computer, and don't put it in an automated GitHub workflow.

### Authors

Write `authors = ("github-username",)` in the plugin class. You can list several. They're written to the plugin's row when the list is created, and the page says “(provided by the plugin)”. Without it, the page shows “not stated”. The source code address comes from `project`.

### Screenshots

Put them in `eavekit_NAME/shots/` in the package and name them `1.webp`, `2.webp` and so on. You can have up to 4, each no larger than 400 KB, in webp, png or jpg. We recommend a landscape image at 16:10. `package-data` in `pyproject.toml` has to include `shots/*`. Without screenshots, Market shows a large icon.

### Folder format

Everything in `plugins/` is a static file. You can host it on any website, and a website can build pages from it.

| File | What it holds |
|---|---|
| `index.json` | `format` is 1, `serial` is the list's serial number, `until` is when it expires, and `plugins` has one row for each version of each plugin. In a row, `languages` is the languages the interface supports, for example `["zh-CN", "en"]`. It's worked out from the package, and left out when it can't be determined |
| `index.sig` | The signature of the file above |
| `NAME-VERSION.eave` | The package. Its fingerprint is `sha256` in its row |
| `shots/FINGERPRINT.webp` | Screenshots. The file names are in `shots` in the plugin's row |

## Troubleshooting

| Situation | What happens or what to do |
|---|---|
| Power is lost during an installation | It's handled automatically at the next start. If the new version had already opened the service, the installation is completed and no new data is lost. If it hadn't, it's rolled back, and if tables were changed, the database is restored too |
| Someone is writing data during an update | If the old version is compatible with the update, a rollback doesn't touch the database and what they wrote is kept. If it isn't, the service is stopped before the backup, and nothing can be written in the meantime |
| The new version changed tables and opened the service, then can't start | There's no rollback, so that an old backup doesn't overwrite new data. New operations aren't accepted, a start is tried every minute, and the page says it needs attention: fix the plugin, or restore from a backup yourself |
| The service can't be stopped, or restoring the database fails | The database isn't changed, new operations aren't accepted, it tries again every minute, and the page says it needs attention |
| After the site is upgraded, a plugin installed from the admin panel isn't compatible | The service can't start, and the log says which plugin it is. Roll back the site, update the plugin, then upgrade the site again |
| You need to go back to an old version after a few days | If only tables and columns were added, install the old version directly. If any were changed or deleted, you can't. Restore the backup from that time, and you'll lose the data since then |

Not tested: several servers sharing one database, or one site running several service processes.

## Upgrade notes

### 0.9.8

For what changed in each version, how to upgrade and whether you can roll back, see [CHANGELOG.md](CHANGELOG.md) (Chinese).

## Development

`eavekit_manager/lines.py`, `lines.json` and `tests/lines_cases.json` are copied from `tools/` in the Downloads plugin, so don't change them here. `known.json` has the English text for official plugins and tags, taken from `words.toml` and `tags.toml` in awesome-eavekit, and is used when the official source isn't connected. When awesome-eavekit adds a plugin or changes wording, update `known.json` too, and check it before a release. Before a release, update `lines.json` to the latest version: `python eavekit_manager/lines.py --from ROUTE_LIST_URL eavekit_manager/lines.json`.

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
python examples/try.py                       # Start the example site
```

[Testing](https://github.com/eavekit/eavekit/blob/main/docs/en/test-a-plugin.md) · [Releasing](https://github.com/eavekit/eavekit/blob/main/docs/release.md) (Chinese)

## License

[Apache-2.0](LICENSE)
