# Dependency licenses

The portal source is publicly visible. No open-source license has been selected or granted for the original application code by this repository. Its dependencies retain their own licenses. Keep their notices when redistributing software or container images.

| Component | License / condition |
| --- | --- |
| Django, Django REST framework | BSD |
| Next.js, React, React DOM, Zod | MIT |
| BuzzForm builder-core and form-core | MIT; retained notice in `licenses/BuzzForm-MIT.txt` |
| Lucide icons | ISC |
| Mona Sans variable font | SIL Open Font License 1.1. Bundled locally through Fontsource. |
| 20 announcement icons from Phosphor Icons 2 (fill) | MIT. See [the license notice](licenses/phosphor-MIT.txt). |
| Selected Grauity 3.5.9 CSS tokens | MIT. See [Newton School’s license notice](licenses/grauity-MIT.txt). |
| PostgreSQL | PostgreSQL License |
| Next.js image dependencies: sharp / bundled libvips | sharp is Apache-2.0; the locked libvips binary packages declare LGPL-3.0-or-later and have their own redistribution obligations |
| caniuse-lite browser compatibility data | CC-BY-4.0 attribution obligations |
| psycopg and binary wheel | LGPL-3.0 with upstream exceptions; retain LGPL texts and comply with redistribution obligations for the unmodified dynamic dependency |
| Pillow, cryptography, HTTPX, Gunicorn, python-dotenv | Their installed notices are retained in the inventory bundle |
| pdfplumber, pdfminer.six (seating plan and timetable reading) | MIT |
| pypdfium2 (pulled in by pdfplumber) | BSD-3-Clause and Apache-2.0, with the bundled PDFium build's own dependency licenses retained in the inventory |
| openpyxl (sheet reading) | MIT |
| google-auth (Calendar service-account signing) | Apache-2.0 |
| pywebpush, py-vapid (phone notifications) | MPL-2.0. Used unmodified. A change to one of their own files must be published under the MPL; the portal's code is not affected. |
| http-ece (pulled in by pywebpush) | MIT |
| aiohttp (pulled in by pywebpush) | Apache-2.0 and MIT |
| ReportLab (development only: builds synthetic test PDFs; not installed in production images) | BSD |

Using the separate psycopg library does not automatically require publishing the application's source. It does require respecting the library's own license, notices, replacement rights and any applicable source offer when redistributing binaries. Do not describe the entire dependency tree as MIT or waive these conditions.

`inventory.json` records versions and declared license metadata from the installed Python environment and npm lockfile, including conditional packages. `THIRD_PARTY_NOTICES.txt` retains available installed dependency license texts. Metadata inventory is evidence, not a legal certification. Review changed dependencies and distribution obligations before releasing images externally.

Regenerate after changing locks:

```sh
.venv/bin/python scripts/license_inventory.py
```

No OpnForm AGPL/Enterprise implementation, unlicensed Formcn source, or Form.io server is included. BuzzForm is used as a headless dependency; the hosted builder application was inspected as upstream reference and is not copied into the portal.

Primary references: [sharp licensing](https://sharp.pixelplumbing.com/install/#licensing), [Psycopg source and license](https://github.com/psycopg/psycopg), and the installed license texts retained in this directory. The LGPL components are dependencies, not a decision to open-source the portal. Review their distribution obligations if delivering binaries or images to another organization.


PDF.js 6.5.438 is Apache-2.0. Its worker, codecs, CMaps and standard fonts are self-hosted; standard-font license notices are included by `scripts/license_inventory.py` and copied with the generated assets. Optional transitive native canvas packages retain their own notices even though the portal uses browser canvas.

ClamAV 1.5.5 was installed separately for local scanning and is GPL-2.0. No ClamAV binary or implementation is bundled in this source repository; the adapter invokes an operator-configured executable. Its [license text](licenses/ClamAV-GPL-2.0.txt) is retained. Distributing ClamAV binaries or images carries its own notice and corresponding-source obligations. This is separate from the license decision for the portal's original code. [Official ClamAV source and license](https://github.com/Cisco-Talos/clamav/blob/clamav-1.5.5/COPYING.txt).
