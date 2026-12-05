# Dependency licenses

The portal source is publicly visible. No open-source license has been selected or granted for the original application code by this repository. Its dependencies retain their own licenses. Keep their notices when redistributing software or container images.

| Component | License / condition |
| --- | --- |
| Django, Django REST framework | BSD |
| Next.js, React, React DOM, Zod | MIT |
| BuzzForm builder-core and form-core | MIT; retained notice in `licenses/BuzzForm-MIT.txt` |
| Lucide icons | ISC |
| DM Sans and Manrope fonts | SIL Open Font License; bundled locally through Fontsource |
| PostgreSQL | PostgreSQL License |
| Next.js image dependencies: sharp / bundled libvips | sharp is Apache-2.0; the locked libvips binary packages declare LGPL-3.0-or-later and have their own redistribution obligations |
| caniuse-lite browser compatibility data | CC-BY-4.0 attribution obligations |
| psycopg and binary wheel | LGPL-3.0 with upstream exceptions; retain LGPL texts and comply with redistribution obligations for the unmodified dynamic dependency |
| Pillow, cryptography, HTTPX, Gunicorn, python-dotenv | Their installed notices are retained in the inventory bundle |

Using the separate psycopg library does not automatically require publishing the application's source. It does require respecting the library's own license, notices, replacement rights and any applicable source offer when redistributing binaries. Do not describe the entire dependency tree as MIT or waive these conditions.

`inventory.json` records versions and declared license metadata from the installed Python environment and npm lockfile, including conditional packages. `THIRD_PARTY_NOTICES.txt` retains available installed dependency license texts. Metadata inventory is evidence, not a legal certification. Review changed dependencies and distribution obligations before releasing images externally.

Regenerate after changing locks:

```sh
.venv/bin/python scripts/license_inventory.py
```

No OpnForm AGPL/Enterprise implementation, unlicensed Formcn source, or Form.io server is included. BuzzForm is used as a headless dependency; the hosted builder application was inspected as upstream reference and is not copied into the portal.

Primary references: [sharp licensing](https://sharp.pixelplumbing.com/install/#licensing), [Psycopg source and license](https://github.com/psycopg/psycopg), and the installed license texts retained in this directory. The LGPL components are dependencies, not a decision to open-source the portal. Review their distribution obligations if delivering binaries or images to another organization.
