# Campus on your own AWS account

You upload one file, fill in one form, and AWS makes a server that runs Campus: the portal, its database, the virus scanner for uploads, private file storage, a nightly backup and alarms by email. Nothing has to be installed on your computer.

**Before you start with real students:** Campus is still in development. A new version may need other database tables, and there is no way yet to carry data over to them. Use it to try Campus and to show it, or stay on one version. [What an update does](#update) explains this.

This template has been checked with Amazon's rules, and its backup and restore were rehearsed, but nobody has made a real stack with it yet. If something does not go as written here, please open an issue.

## What you need

- An AWS account, signed in with a user who may create servers, roles and buckets
- A name for the site, such as `campus.college.example`, and access to the settings of its domain
- About an hour, most of it waiting

Do everything in **one AWS region**, close to your students. The region is at the top right of the AWS website.

## What it costs

| Part | About, each month |
| --- | --- |
| Server `t4g.large` | US$ 33 in Mumbai, US$ 49 in Virginia |
| Disk of 40 GB and the public address | US$ 7 |
| Files, backups, alarms and a few thousand emails | US$ 1 to 3 |

These are list prices from January 2027, collected from price comparison sites. Check them in the [AWS calculator](https://calculator.aws). A demonstration can use `t4g.small`, which costs about a quarter of the server price.

`t4g.large` is a starting point. The parts of Campus may use about 8 GB of memory together, mostly for the virus scanner. [Size and limits](../../docs/ARCHITECTURE.md#size-and-limits) says how the portal was measured. It was not measured on this server.

## 1. Let Amazon send your emails

1. Open **Amazon SES → Identities → Create identity**. Choose **Domain**, enter your domain, and add the records that SES shows to the settings of your domain. Wait until SES says **Verified**.
2. A new account may only send to addresses that you confirmed. Open **Account dashboard → Request production access**. Say that you send notices to the students and staff of your college, who are all known to you. Amazon usually answers within a day. You can go on without waiting.

## 2. Keep your Google keys in AWS

Students sign in with their college Google account. You can do this step later, but students cannot sign in before it.

1. In the [Google Cloud console](https://console.cloud.google.com/apis/credentials), make an **OAuth client ID** for a **web application**. Under **Authorized redirect URIs** add `https://YOUR-SITE/api/student-google/callback`.
2. In AWS, open **Systems Manager → Parameter Store → Create parameter**. Name it `/campus/env` and choose the type **SecureString**. As its value, paste the lines you need from [`env.example`](env.example) with your keys filled in.

Never put these keys in the repository, in the form of step 3 or in an email.

## 3. Create the server

1. Download [`campus.yml`](campus.yml).
2. Open **CloudFormation → Create stack → With new resources**. Choose **Upload a template file** and pick the file.
3. Name the stack `campus` and fill in the form. Each field says what it wants.
4. On the next page, under **Stack failure options**, choose **Preserve successfully provisioned resources**. If the setup stops, the server is then still there to look at.
5. Agree that AWS may create a role, and choose **Submit**.

**Give the site its address while you wait.** Open the **Resources** tab after a minute, find `Address`, and add an **A record** for your site with this address to the settings of your domain. If your domain is in Route 53 and you filled in the zone, this happens by itself.

The server builds Campus itself, so the stack needs 15 to 40 minutes. It is done when it says **CREATE_COMPLETE**. Amazon also sends an email to your alarm address: choose **Confirm subscription** in it, or no alarm reaches you.

## 4. Sign in first

1. Open **Systems Manager → Parameter Store** and the parameter `/campus/STACK/logins`. Choose **Show decrypted value**.
2. Open your site, sign in with that name and password, and choose a new password. Campus asks for it.
3. Delete the parameter.

Then set up your college: the academic year, batches and subjects, then the students. [Initialize an empty college](../../docs/OPERATIONS.md#initialize-an-empty-college) has the order.

## Check that it works

- [ ] The site opens with a lock in the address bar.
- [ ] You can sign in, and a student can sign in with Google.
- [ ] **Forgot password** sends you an email.
- [ ] A small PDF that you attach to a draft is accepted after its scan.
- [ ] The bucket in the **Outputs** tab has a file under `backups/`.
- [ ] You confirmed the email for alarms.

## A command line on the server

Everything below runs on the server. In the **Outputs** tab, open the link beside `OpenASession` and choose **Start session**. There is no SSH, and no key to look after. Then type `sudo -i`.

## Update

```sh
/opt/portal/deploy/aws/update
```

It copies the database first, gets the newest version, builds it and starts it. The site is away for a few moments. To choose a version, put its branch or tag after the command.

If the new version needs other tables, the update stops before it touches the running portal and names them. The portal stays on the version it had. Bring its files back too with `git -C /opt/portal checkout -`.

Use the same command after you change `/campus/env`, because the server reads your keys only then.

**Larger server or disk:** in EC2, stop the server, choose **Actions → Instance settings → Change instance type**, and start it again. Do not use **Update stack** for this. A stack update can ask for a newer image of Ubuntu, which would mean a new and empty server. The template is made so that such an update fails and your server stays.

## Backups

A copy of the database goes to `backups/` in your bucket every night at about 20:30 UTC, and stays for 30 days. Uploaded files are in the same bucket, and a deleted file can be brought back for 30 days. The server can add copies but not delete them. If no copy arrives for two days, or the disk is more than 80% full, you get an email.

Make a copy now with `systemctl start portal-backup`. See what went wrong with `journalctl -u portal-backup`.

### Put a copy back

Look up the name of the copy and of the bucket in S3, then:

```sh
/opt/portal/deploy/aws/restore BUCKET REGION 2027-01-31-203512.tar
```

The site is away for some minutes. What was entered after that copy is gone from the site. The database from before is kept in `/srv/portal` and comes back by itself if the copy does not work. Emails that were waiting when the copy was made may be sent a second time.

**On a new server:** create a new stack first. It has a bucket of its own, so copy the files over in **CloudShell**, and then restore as above with the new bucket:

```sh
aws s3 sync s3://OLD-BUCKET/uploads s3://NEW-BUCKET/uploads
aws s3 cp s3://OLD-BUCKET/backups/NAME s3://NEW-BUCKET/backups/NAME
```

Try this once before you need it. A backup that was never put back is only a hope.

## Remove it

1. Make a last copy with `systemctl start portal-backup`, and check that it is in the bucket.
2. Delete the stack in CloudFormation. **The server and its database are then gone.**
3. The bucket stays, with the files and the copies of the last 30 days. Delete it yourself when nobody needs them any more, and the parameters in Parameter Store too.

To guard against deleting the stack by accident, turn on **Termination protection** for it.

## When something goes wrong

| What you see | What to do |
| --- | --- |
| The stack failed at `Running` | Open a session and read `/var/log/portal-setup.log`. Correct what it names, delete the stack and its bucket, and create it again |
| The stack failed at `Server` with *not supported* or *capacity* | Choose another size, or create the stack in another region |
| The browser warns about the certificate, or the site does not open | The A record is missing or new. Once `nslookup YOUR-SITE` shows the address, run `docker restart portal-gateway-1` |
| No email arrives | SES still allows only confirmed addresses, or the sender in the form is not verified in this region |
| Google says *redirect_uri_mismatch* | The address in the Google console is not exactly the one in the **Outputs** tab |
| Uploads stay at *Waiting for malware scan* | The scanner loads its signatures for some minutes after a start. `docker logs portal-clamav-1` shows how far it is |

## How it is kept safe

- Only the website is open to the internet. `/admin` is closed from outside.
- The server has no AWS key on it. Its role may use its own bucket, send from your one address, and read the one parameter with your keys. Only the containers that need the role can reach it.
- Files, disk and keys are encrypted, and the bucket cannot be made public.
- Campus limits how much one person or one address may ask for. That does not stop a flood from thousands of computers. For that, put a service such as Cloudflare in front.
