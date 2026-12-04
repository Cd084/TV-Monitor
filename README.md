# TV Monitor

Scans a pool of drives for TV shows, compares what's on disk with TheTVDB, and lists aired episodes you don't have, newest first.

It's a small self-hosted web app: Python and Flask, with SQLite for its data. Run it with systemd or Docker.

Metadata provided by [TheTVDB](https://thetvdb.com). Please consider adding missing information or subscribing. TV Monitor is an independent project, not affiliated with or endorsed by TheTVDB.

![Missing episodes, newest first, with a tick for ones set up for retrieval](docs/screenshots/missing.png)

| Shows | Settings |
|---|---|
| ![Every show found, with per-show start season and ignore](docs/screenshots/shows.png) | ![TheTVDB key, what counts as missing, and the schedule](docs/screenshots/settings.png) |

## Requirements

- Linux with systemd (Rocky/RHEL/Alma 8+, Fedora, Debian 11+, Ubuntu 20.04+, …) or Docker
- Python 3.9+ (the stock `python3` on Rocky 9 is fine)
- A TheTVDB v4 API key: <https://thetvdb.com/api-information>

## Folder layout it expects

```
/mnt/disk1/TVShows/
  Show Name {tvdb-123456}/
    Season 1/
      Show Name S01E01.mkv
```

The show is matched by the `{tvdb-…}` id in the folder name. Episodes come from the `SxxEyy` in each file name. It also understands `S01E01E02`, `S01E01-E02`, `S01E01-03`, `1x01`, and air-date names like `2024.05.01`. If the same show is on several drives, the folders are merged.

A folder without a `{tvdb-…}` id can't be checked. If it looks like a show (it has `Season N` folders or episode-named files inside), it's listed on the **Shows** page under **Needs attention** instead of being skipped silently. A mistyped tag like `(tvdb-123}` or `[tvdb-123}` gets a suggested corrected name, and an `{imdb-…}` tag is pointed out. The id is on the show's TheTVDB page. Rename the folder and the next scan picks it up. To stop seeing a folder that isn't on TheTVDB, **Dismiss** it; dismissed folders can be restored.

## Install (systemd)

Get the code onto the server, then run the installer:

```bash
git clone https://github.com/Cd084/TV-Monitor.git tvmonitor
cd tvmonitor
sudo bash deploy/install.sh --user plex --open-firewall
```

- `--user plex` runs the service as the Plex user, which can already read your media. Leave it out and a dedicated `tvmonitor` user is created; that user then needs read access to the TV folders.
- `--open-firewall` opens the port in firewalld. Leave it out and the script just prints the command.
- `--port 9494` sets the port (9494 is the default). Re-run with a different `--port` to change it later.

Then open `http://<server>:9494`, go to **Settings**, add your scan locations, enter the API key, and click **Run scan now**.

| What | Where |
|---|---|
| Code + virtualenv | `/opt/tvmonitor` |
| Database | `/var/lib/tvmonitor/tvmonitor.db` |
| Host/port/login | `/etc/tvmonitor/tvmonitor.env` |
| Logs | `journalctl -u tvmonitor -f` |

To remove it, run `sudo bash deploy/uninstall.sh` (add `--purge` to delete the data too).

## Upgrade (systemd)

Update the copy you installed from, rather than cloning again. A second `git clone` into the same place fails with *destination path already exists*. The installer then runs from your old copy and reinstalls the old version.

```bash
cd tvmonitor             # the folder you cloned into the first time
git pull
sudo bash deploy/install.sh --user plex
```

- Use the same `--user` as the first install. The installer doesn't remember it, and without it the service switches to a new `tvmonitor` user that may not be able to read your media.
- `--port` and `--open-firewall` aren't needed again. Your port, login, data and ticks are all kept.
- If `git pull` says *not a git repository*, the folder was copied rather than cloned. Move it aside (`mv tvmonitor tvmonitor.old`), clone again, and run the installer from the new folder. Your data lives in `/var/lib/tvmonitor`, not in that folder, so nothing is lost.
- To check the version, run `git log --oneline -1` after the pull, or look at the number in the web UI footer.

**Login:** by default the web UI has no password. To require one, uncomment `TVMONITOR_USER` / `TVMONITOR_PASSWORD` in `/etc/tvmonitor/tvmonitor.env`, then run `systemctl restart tvmonitor`.

## Docker (alternative)

Edit the volume lines in `docker-compose.yml` and run `docker compose up -d`. Then add the container paths (`/media/disk1`, …) as scan locations. On SELinux hosts such as Rocky, see the note in the compose file.

## Settings

- **Scan locations**: add, remove, or disable them, with a folder browser. If a location goes offline, the scan reports a warning. Its shows drop off the list until the location is back, and your ticks are kept.
- **Specials**: Season 0 is skipped unless you turn it on.
- **Start at season N**: a global default, overridable per show on the **Shows** page. Each show can also be ignored there.
- **Grace period**: how many days after the air date before an episode counts as missing. Episodes not yet aired, or with no air date, are never counted.
- **Episode order**: aired order by default, or DVD/absolute/etc.
- **Schedule**: once a day at a set time (default 03:00), every N hours, or off. **Run scan now** works on every page.
- **Cache**: TheTVDB data is reused for 12 hours by default, so a re-scan after adding files is quick.

## Issues bar

When something needs your attention, a bar at the top of every page says how many issues there are, with a link to where each one is fixed:

- folders without a TheTVDB id (see [Folder layout](#folder-layout-it-expects));
- shows that couldn't be checked, usually because TheTVDB no longer knows the id in the folder name (merged or removed). Correct the id, or tick **Ignore** for that show;
- scan locations that are unavailable;
- a last scan that failed (hover the link to see why).

The bar disappears once there's nothing left to fix.

## Main screen

Missing episodes are sorted newest air date first. Tick **Set up** when an episode is set up for retrieval. The tick is saved, and the episode drops off the list once the file appears on disk. You can filter the list by text and hide ticked episodes.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python run.py            # http://127.0.0.1:9494, data in ./data
python -m unittest discover -s tests
```

## Privacy and security

- TV Monitor reads file and folder names on your drives, and talks only to **TheTVDB's API**. It sends TheTVDB the show IDs from your folder names, your API key, and your subscriber PIN if you entered one.
- Nothing else leaves the server. There are no ads, no analytics and no tracking.
- The web UI has **no password by default**. Set one (see **Login** above) if anyone else can reach the port, and don't expose it to the internet without one.

## Problems and ideas

Please [open an issue](https://github.com/Cd084/TV-Monitor/issues). Include:
- your OS, and whether you use systemd or Docker;
- an example folder or file name that isn't recognised, if that's the problem;
- what you expected, and what happened instead.

## Licence

Copyright © 2026 Cd084.

TV Monitor is free software: you can share and change it under the terms of the [GNU General Public License v3.0](LICENSE). If you distribute a modified version, you must make its source code available under the same licence. It comes with no warranty.
