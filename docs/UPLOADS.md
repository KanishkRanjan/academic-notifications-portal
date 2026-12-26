# Upload scanning and protected attachments

The portal stores every attachment and form response file in a private AWS S3 bucket under `uploads/<UUID>`. PostgreSQL stores the original filename, type, size, SHA-256 digest, ownership and scan state. The browser sends the file to Django, and Django validates its size and format before writing it to S3. No request holds the lock of the portal while it waits for S3, so a slow store delays only the person who sends the file. The scan worker reads and verifies the object, runs ClamAV against a temporary file, and discards the temporary file. Django serves authorized downloads and previews after verifying the S3 bytes.

## Configure S3

Set `UPLOAD_S3_BUCKET` to a private general purpose bucket and `UPLOAD_S3_REGION` to its AWS region. Configure both Django and the scanner with the AWS SDK credential chain. Prefer an execution role or a local AWS profile with temporary credentials. Keep credentials in the server environment or AWS credential store.

Enable S3 Block Public Access, bucket owner enforced object ownership, and default server-side encryption. Use HTTPS and scope permissions to the bucket's `uploads/*` objects. The web service needs `s3:PutObject` and `s3:GetObject`, plus `s3:DeleteObject` for failed-write cleanup. The scanner needs `s3:GetObject`. Use S3 versioning and a retention policy that covers the age of your database backups. S3 charges for storage and requests, and transfer charges depend on where the portal runs. [Amazon S3 pricing](https://aws.amazon.com/s3/pricing/)

On a developer's machine, a profile that signs in with `aws login` also needs the `awscrt` package. `scripts/bootstrap` installs it with the development dependencies. The deployed image leaves it out, so use an execution role there.

If people see "File storage is unavailable", read the server log. The line names the upload and the kind of error, and leaves out private details:

| Log line ends with | Likely cause |
| --- | --- |
| `MissingDependencyException` | `awscrt` is not installed. Run `uv sync --locked`. |
| `NoCredentialsError`, or a name starting with `Login` | Nobody is signed in to AWS, or the sign-in ended. Sign in again. |
| `ClientError AccessDenied` | The signed-in identity may not use this bucket. |
| `ClientError NoSuchBucket` | Wrong bucket name. |
| `EndpointConnectionError` or a name ending in `TimeoutError` | No connection to AWS. |

With no bucket configured, upload requests return an explicit error. Files previously written to disk are unavailable through the new storage path and must be uploaded again if needed.

## Configure and operate the scanner

Install a maintained ClamAV executable and update its official signature databases using FreshClam. The repository supplies an adapter, not a bundled ClamAV installation:

```dotenv
UPLOAD_SCAN_COMMAND=/absolute/path/to/academic-notifications-portal/scripts/clamav-scan
UPLOAD_SCAN_TIMEOUT=60
CLAMAV_BINARY=/usr/bin/clamscan
CLAMAV_DATABASE=/var/lib/clamav
CLAMAV_TMPDIR=/absolute/private/scanner-temp
```

Create the database and temporary directories with permissions appropriate to the unprivileged worker. For ClamAV versions using detached CVD signatures, set `CVD_CERTS_DIR` if the official certificate directory differs from the installation default. Do not disable signature verification. Restart Django and the worker after changing configuration.

On the owner's Mac, all scanner executables, signatures, temporary files and application storage must be on mounted `/Volumes/Shared`. The adapter rejects a macOS temporary directory outside that volume. The local setup uses `/Volumes/Shared/academic-portal-scanner`. The official 1.5.5 package was checked against its release SHA-256 and Apple/Cisco package signature, extracted and relocated to that volume, then locally signed after adjusting executable library paths. These local binaries and databases are not committed or distributed by this repository.

Run one pass with:

```sh
./scripts/manage scan_uploads --limit 20
```

Or supervise a continuing worker:

```sh
./scripts/manage scan_uploads --watch --interval 5
```

`./scripts/dev` starts the watching scanner alongside Django and Next.js. Production must supervise the worker separately and schedule FreshClam updates. The Compose `scanning` profile defines three services. `scanner` fetches waiting files and records the results, and `signatures` updates the signatures. `clamav` alone opens the files: it runs `scripts/clamav-service`, which has no network, no database and no secret, and answers `scripts/clamav-ask` over a socket in a shared volume. So a file that breaks ClamAV reaches nothing else. Verify the official signature update and an actual scan in the target environment before allowing real uploads. Missing configuration leaves uploads quarantined. A configured but missing executable, timeout, invalid database or other scanner error never releases a file.

The adapter passes resource limits and blocks encrypted/over-limit documents through ClamAV alerts. It rejects official databases older than three days. It uses no shell expansion, file removal, cloud upload or user-supplied scanner flags. It suppresses raw scanner output so document content, paths and signature details do not enter application logs. Operators should diagnose scanner/database availability separately using controlled test files.

## States and recovery

| State | Meaning | Available action |
| --- | --- | --- |
| Waiting for scan | Stored in quarantine, including a scheduled retry after a transient failure | Refresh status; operate the worker |
| Scanning | A worker claimed the file | Wait and refresh |
| Scan passed | Scanner returned exit 0 and stored bytes still match the uploaded digest | Authorized preview/download, publication or submission |
| Scan skipped | Authorized scan override recorded for a new announcement attachment | The attachment can be published and is labeled as unscanned |
| File rejected | Scanner returned exit 1, including threat or configured blocking alerts | Replace the file; rejected files cannot be manually approved |
| Scan failed | Attempts were exhausted or a worker was interrupted | Correct scanner/storage configuration and request a retry |

Exit 2 and other nonzero errors are distinct from a detection. Errors retry with backoff up to three attempts. A stale running claim becomes a blocked error and requires retry. PostgreSQL row claims prevent two workers scanning the same upload at once. Timeouts and worker interruption terminate the scanner process group. Scan outcomes and user retry/removal actions have audit records; no API accepts a client-supplied clean result.

Upload owners can retry their pending unsubmitted form files and their own draft attachments. Scoped `files.scan` permission allows retrying eligible uploads in that area. A retry cannot override a rejection. Writers can **Remove from draft** while the revision is still a draft. This detaches the attachment and retains the record and S3 object for later operational retention handling. Published attachments cannot be removed through that action. Files that were added to a form and never sent are deleted after 15 days, once the form is closed or replaced or the scan rejected the file. Retention tooling for detached attachments remains follow-up work.

## Announcement scan override

Grant the scoped role permission `files.scan.skip` only to staff who need to release an urgent announcement attachment. They also need write access to that announcement. On a saved announcement draft, choose **Attach without scan**, select a file, and enter a reason. The file still uses S3 and the same type, size, and checksum validation. The audit log records the actor, upload and reason, and the published post labels the file **Malware scan skipped**.

This applies only to new files on announcement drafts. Policies, exam notices, other content and student form uploads still require a clean scan. Existing rejected attachments remain blocked. Email alerts are tracked in [project status](STATUS.md#remaining-work).

Students retain the uploaded file reference while scanning. Use **Refresh scan status** after the worker runs, then submit after a passed result. A pending or rejected file produces an explanatory submission error. A new file takes the place of the old one once it is uploaded, so the old one stays when the new one is refused. A file on an optional question can be removed. Response submission is disabled while an upload request is in progress.

## File validation and reading

The 10 MB limit is enforced against bytes read as well as reported size. Images are verified with Pillow. PDFs need the expected signature. DOCX/XLSX containers require their expected core entries; encrypted, macro-containing and oversized containers are rejected before scanning. These format checks and antivirus scanning reduce risk; they do not prove that a document is harmless or fully valid in every editor.

The worker verifies the stored size/digest before and after the scan. Downloads and form submissions verify the same stored bytes. Missing, replaced and symlinked files fail closed. Downloads stream the verified in-memory bytes, preventing a later path replacement from changing the response.

Published, effective, nonwithdrawn content attachments are public. When a correction replaces a version, its files are left to staff who work with that post or read its reports; only the old versions of a policy stay public. Draft and future-effective files remain permission protected. Response files remain private to their owner and authorized response staff, with initial-password restrictions intact. Word/Excel downloads use attachment disposition. Private file responses are not cached; the restrictive content security policy is retained.

PDF.js 6.5.438 renders public post PDFs locally with page controls, responsive canvas rendering, readable page text and a direct-file fallback. Worker, font, CMap and codec assets come from the locked package through `npm postinstall`; they are served locally, not fetched from a CDN. PDF scripts and interactive forms are not executed by this preview component. Images display inline. Direct browser-native PDF handling varies by browser; the in-page PDF.js preview avoids that dependency.

## Verification and licenses

Run the normal suite with `./scripts/check`. Real-engine integration tests are opt-in:

```sh
PORTAL_TEST_SCAN_COMMAND=/absolute/path/to/scripts/clamav-scan ./scripts/check
```

The real-engine cases scan clean PDF, PNG, DOCX and XLSX fixtures and reject the harmless standard EICAR test file inside a DOCX archive. They also exercise publication, response submission, byte-preserving downloads and private-file denial. Without the variable, the two real-engine cases are explicitly skipped. Simulated scanner processes in the remaining tests exercise errors, timeouts, integrity and authorization; they are not evidence of antivirus detection. The default tests use Moto to exercise S3 calls without AWS credentials. The real ClamAV tests use the same S3 test double. Verify upload, scan, and download against the configured AWS bucket before rollout.

ClamAV is an optional, separately installed GPL-2.0 executable. The portal does not import libclamav or copy its implementation. Distributors of ClamAV binaries must meet its license/source obligations; calling it does not make the whole dependency tree permissively licensed. The retained [ClamAV license](licenses/ClamAV-GPL-2.0.txt) and [upstream source](https://github.com/Cisco-Talos/clamav) describe its terms. PDF.js uses Apache-2.0; its bundled font notices are retained in the dependency notices and generated assets. See [dependency licensing](LICENSES.md).

References: [ClamAV scanning](https://docs.clamav.net/manual/Usage/Scanning.html), [official command and exit-code reference](https://github.com/Cisco-Talos/clamav/blob/main/docs/man/clamscan.1.in), [FreshClam](https://docs.clamav.net/manual/Usage/SignatureManagement.html) and [PDF.js examples](https://mozilla.github.io/pdf.js/examples/).
