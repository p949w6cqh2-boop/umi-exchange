# Going back: when a release went wrong

For whoever looks after the site: maybe alone, maybe at night, maybe on a phone. Part 1 takes about
two minutes and needs no laptop.

- **The site broke right after a release:** part 1.
- **The site is down and nobody released anything:** the server may have restarted. Start with part 1
  anyway. It looks first, and says so if that is what happened.

## Part 1. Put the last version back

1. Get to the server's own prompt, `root@umi-droplet`.
   - On the laptop: `ssh root@157.230.185.124`
   - On a phone or any other computer: sign in at DigitalOcean, open the droplet, then **Access**, then
     **Launch Droplet Console**. It signs you in by itself, with no password.
2. Type this and press Enter:

   ```bash
   /opt/umi-exchange/scripts/go-back.sh
   ```

3. It has changed nothing yet. It says which version is on and which one it would put back. If that
   looks right, type `yes` and press Enter. It waits five minutes for you, then stops by itself.
4. Wait for `DONE`. Then open the site and look.

After `yes` it goes on by itself. If the window closes, open it again and run the same line: it says
where the site is.

Nothing people saved is lost. What only the newer version could do is gone until it is repaired.

### If it says something else

| It says | What that means | What to do |
|---|---|---|
| The keys are not on this server | The server has restarted since the last release | Part 2 |
| The site is already being changed | A release is running, someone is already doing this, or a window that lost its line is still waiting for its `yes` | Wait five minutes, look at the site, then run it again |
| The site is already on that version | The last saved version is the one that is on, so the trouble is somewhere else, or older | It lists what else is saved. To pick one: `scripts/go-back.sh <version>` |
| It did not start | That version can't run with what is on the server now | Try another one from its list |
| The database no longer fits it | The newer version changed the database in a way the older one can't live with | Not alone, and not in a hurry: `docs/deploy-runbook.md`, "Rollback" |
| It has not said it is well | It was started, and two minutes later it still isn't answering | Look at the site. If it's down, run the line it prints, which undoes this |

## Part 2. The keys are gone, and only the laptop can bring the site back

On the server the keys live only in its memory, so a restart clears them. On the laptop:

```bash
cd ~/umi-exchange
UMI_DROPLET=root@157.230.185.124 scripts/deploy-with-keys.sh deploy
```

It takes about half a minute and ends with `worker started; deploy done`. The site comes back on the
version it was on. If that's the one that broke, do part 1 next.

If the line drops on the way, the release goes on without it. Don't start another. This says how it ended:

```bash
UMI_DROPLET=root@157.230.185.124 scripts/deploy-with-keys.sh follow
```

If nobody can get to the laptop, the sealed envelope is the other way to the keys
(`docs/key-custody-design.md`).

## Don't

- **Don't restart the server, switch it off, or press "Reset Root Password"**, which restarts it too.
  Any of those clears the keys, and then part 1 can't help any more.
- **Don't tidy up** with `docker image prune -a` or `docker system prune -a`. They throw away the saved
  versions.
- **Don't begin with the runbook's "Rollback".** It replaces the database, and what people did since the
  backup is lost. It's for the one case where part 1 says the database no longer fits, and it needs the
  computer that holds the key, because the backups are locked.

## Afterwards

- The newer version is still on the server. The last line you saw says how to put it back.
- Tell whoever makes the releases, so the next one carries the repair.
- `/health/` names the older commit now, and that is right. The code in `/opt/umi-exchange` is still the
  newer one. It does nothing until the next build.
- A page that only the newer version had is gone with it. If a monitor watches that page it goes red, and
  that is not a fault. `/health/mail/` is one: versions from before 2026-12-25 don't have it.

## What was tried, and what was not

On 2026-12-26, on a scratch server with the same system, Docker and Compose versions as the real one, real
ssh and throwaway keys: back and forward again; run twice; the window closed in the seconds the site was
down; during a release; after a release that was killed halfway; after a restart; with an older version
that could not start; with one that started and then wasn't well; and with a database that had moved on.
The site was away for about five seconds each time. The server is slower, so the script says up to half a
minute.

**Not tried yet:** step 1 from a phone, and any of this on the real server.

How it works is in the first lines of `scripts/go-back.sh`, and why it can work at all is in
`docs/key-custody-design.md`, Ninth entry.
