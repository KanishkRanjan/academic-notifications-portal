---
name: aws-deploy
description: Install, update, back up, restore or repair Campus on Amazon Web Services, or change the files in deploy/aws. Use when somebody wants their own Campus server on AWS, when a stack or update failed, or when a backup is missing.
---

# Campus on AWS

`deploy/aws/README.md` is the guide for people. Follow it in its order and do not invent another way. This page is what an agent has to know besides.

Two setups exist. `deploy/aws/campus.yml` is for other colleges. `deploy/aws-server` runs the owner's demonstration only; leave it alone unless the task is about that server.

## Ask first

Creating a stack costs money every month. Updating a running portal takes it away for moments. Deleting loses the database. Each of these needs the person's yes for this one time, with the account, region and name of the stack.

## Never

- Never print, log, copy or commit the value of `/campus/env`, of a `…/logins` parameter, or the files `portal.env`, `own.env` and `compose.env` in `/srv/portal`. To see whether a key is there, list the **names** only: `sed 's/=.*//' /srv/portal/portal.env`.
- Never open a port, add an SSH key or put an AWS key on the server. Use Session Manager and the role.
- Never delete the bucket, `/srv/portal/postgres` or a `postgres-before-…` folder by yourself.
- Never use `--demo` or `seed_demo --reset` where real people are. They invent people, and the second one erases everything.
- Never use **Update stack** to change the server's image. The template makes it fail on purpose, because a new server starts empty.

## The order, and what to check after each step

| Step | Good when |
| --- | --- |
| Sender confirmed in SES, same region | `aws sesv2 get-email-identity` says `VerifiedForSendingStatus: true` |
| Keys in `/campus/env` | The parameter exists as `SecureString`. Do not read it |
| Stack created | `CREATE_COMPLETE`. If not: `/var/log/portal-setup.log` on the server |
| Name points to the server | `nslookup SITE` gives the address from the outputs |
| Certificate | `curl -sS https://SITE/api/health` answers without `-k` |
| First sign-in | The owner does this. Never sign in for them |
| Backup | `systemctl start portal-backup`, then a new file under `backups/` |
| Update | `deploy/aws/update` ends with *The portal runs at*, and the health check answers |

If an update names tables that differ, it stopped before it touched the running portal. There is no way to carry the data over. Tell the person, and leave the old version running.

## Changing these files

```sh
uvx cfn-lint deploy/aws/campus.yml
uvx --from shellcheck-py shellcheck deploy/server-setup deploy/rehearse deploy/aws/backup deploy/aws/restore deploy/aws/update
```

- Values from the form end up in a shell script, so every parameter keeps its strict `AllowedPattern`.
- The server's role gets one right for one thing. It can add backups and not delete them: whoever breaks in must not be able to remove the way back.
- `deploy/rehearse` runs the same backup and restore in GitHub's checks with a folder in place of the bucket. Keep both in step.
- A template is proven only by a real stack. Until somebody made one, say "not tried on AWS".
