# সহায়.bd (SADKA) — Cloudflare-এ চালানো

একই Django অ্যাপ Cloudflare Containers-এ চলে (SellPunch যেভাবে চলে)। `main`-এ push করলে নিজে থেকে নতুন কোড লাইভ হয়।

```
দাতা ──► Cloudflare Worker (src/index.ts) ──► Django কন্টেইনার (../Dockerfile, gunicorn :8080) ──► Neon Postgres
            │  /media/... সরাসরি R2 বাকেট sadka-media থেকে        │                                    (Singapore)
            │  /static/ Cloudflare cache থেকে                      └─► ছবি/রসিদ আপলোড → R2 (sadka-media)
            │  প্রতি ৫ মিনিটে জাগিয়ে রাখে (/healthz/, ডাটাবেস ছোঁয় না)
            └  রোজ সকাল ১০টায় নিয়মিত সদকার রিমাইন্ডার (/internal/cron/daily/)
```

| ফাইল | কাজ |
| --- | --- |
| `../Dockerfile` | Django ইমেজ: requirements, collectstatic, gunicorn |
| `../deploy/container-start.sh` | কন্টেইনার চালু হলে আগে `migrate`, ক্যাশ টেবিল, স্টাফ রোল, প্রথম অ্যাডমিন — তারপর gunicorn |
| `wrangler.jsonc` | Worker-এর নাম (`sadka`), কন্টেইনারের সাইজ (`basic`), অঞ্চল (`APAC`), R2 বাকেট, cron |
| `src/index.ts` | রিকোয়েস্ট কন্টেইনারে, Secrets → কন্টেইনারের env, `/media/` R2 থেকে, জাগিয়ে রাখা, দৈনিক কাজ |
| `src/retry.ts` | কন্টেইনার নতুন করে চালু হওয়ার মুহূর্তে সংযোগ কাটলে নিজে আবার চেষ্টা / বাংলায় বুঝিয়ে বলা পাতা |
| `../scripts/db_backup.py`, `../.github/workflows/db-backup.yml` | রোজ রাতে ডাটাবেসের এনক্রিপ্ট করা ব্যাকআপ R2-র `sadka-backups` বাকেটে |

R2 বাকেট দুটো (`sadka-media`, `sadka-backups`) আগেই বানানো আছে।

---

## ১) ডাটাবেস — Neon (৫ মিনিট)

1. https://console.neon.tech → **New project** → নাম `sadka`, Postgres 17, Region **AWS Asia Pacific (Singapore)**।
2. Dashboard → **Connect** → "Connection pooling" চালু রেখে লিংকটা কপি করুন
   (`postgresql://...-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`)। এটাই `DATABASE_URL`।

## ২) R2-র চাবি (৩ মিনিট)

Cloudflare ড্যাশবোর্ড → **R2** → **Manage API tokens** (API → Manage API Tokens) → **Create Account API token**:
- নাম `sadka`, Permission **Object Read & Write**, Specify bucket(s): `sadka-media` আর `sadka-backups`
- তৈরি হলে দেখাবে: **Access Key ID**, **Secret Access Key** আর S3 endpoint
  (`https://<account-id>.r2.cloudflarestorage.com` — এর `<account-id>` অংশটাই `R2_ACCOUNT_ID`)। তিনটাই কপি করে রাখুন, পরে আর দেখায় না।

## ৩) Worker বানানো (১০ মিনিট)

Workers & Pages → **Create application** → **Import a repository** → GitHub → `Mdmunnaa/SADKA`:
- Project name: **`sadka`** (wrangler.jsonc-এর `name`-এর সাথে হুবহু)
- Build command: খালি
- Deploy command: **`npx wrangler deploy`**
- Advanced settings → Root directory: **`cloudflare`**
- **Deploy** — প্রথমবার ৫–১০ মিনিট (ইমেজ বানায়)।

## ৪) Secrets (৫ মিনিট)

Worker `sadka` → Settings → **Variables and Secrets** → Add → Type **Secret**:

| নাম | মান |
| --- | --- |
| `SECRET_KEY` | ৫০ অক্ষরের এলোমেলো লেখা (`python -c "import secrets; print(secrets.token_urlsafe(50))"`) — বদলালে সবাই লগআউট |
| `DATABASE_URL` | ধাপ ১-এর Neon লিংক |
| `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | ধাপ ২ (`R2_BUCKET_NAME` = `sadka-media` wrangler.jsonc-এই আছে) |
| `CRON_SECRET` | আরেকটা ৪০ অক্ষরের এলোমেলো লেখা — রোজের রিমাইন্ডার চালায় |
| `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_PASSWORD` | প্রথম অ্যাডমিন অ্যাকাউন্ট — কন্টেইনার চালু হলে নিজে বানায় (একবারই; পরে মুছে দিতে পারেন) |

পরে লাগলে (দেওয়ামাত্র চালু হয়):

| কাজ | Secrets |
| --- | --- |
| SMS (SMS Gateway BD — SellPunch/Edumi-র একই অ্যাকাউন্ট) | `SMS_GATEWAY_CLIENT_ID`, `SMS_GATEWAY_API_KEY` |
| পেমেন্ট গেটওয়ে | `ACTIVE_PAYMENT_GATEWAY` (`sslcommerz` / `aamarpay`), `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWORD`, `SSLCOMMERZ_SANDBOX=False` — অথবা `AAMARPAY_*` |
| ইমেইল (যাচাই লিংক, পাসওয়ার্ড রিসেট, রসিদ) | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, `ADMINS` |
| অ্যাডমিন প্যানেলের ঠিকানা লুকানো | `ADMIN_URL` (যেমন `sohay-office-7k2/`) |

**দেবেন না:** `DEBUG`, `PORT`, `CLOUDFLARE_CONTAINER`, `CACHE_BACKEND`, `ALLOWED_HOSTS` — Worker নিজে ঠিক করে দেয়।

Secret বদলালে Worker নতুন Secrets নিয়ে নতুন কন্টেইনার চালু করে (পুরনোটা ১৫ মিনিটে ঘুমায়)।

## ৫) খুলে দেখা

**https://sadka.&lt;আপনার-অ্যাকাউন্ট&gt;.workers.dev** — প্রথমবার ১–২ মিনিট লাগতে পারে
("There is no Container instance available" দেখালে একটু পরে)। তারপর `/admin/`-এ ধাপ ৪-এর ইমেইল/পাসওয়ার্ডে লগইন →
Site settings, ট্রাস্টি, ক্যাম্পেইন বসান।

লগ: Workers & Pages → `sadka` → **Observability** (কন্টেইনারের gunicorn লগও এখানে)।

## নিজের ডোমেইন (যেমন sohay.bd)

1. ডোমেইনটা Cloudflare-এ যোগ করুন (Add a domain → nameserver বদলান)।
2. Worker `sadka` → Settings → Domains & Routes → **Add → Custom domain** → `sohay.bd`, আবার `www.sohay.bd`।
3. `wrangler.jsonc`-এ `"PRIMARY_HOST": "sohay.bd"` করে push করুন — http→https, www→মূল ঠিকানা, CSRF, লিংক সব নিজে ঠিক হয়।

## ডাটাবেস ব্যাকআপ (রোজ রাত ১:৪৫, ঢাকা)

GitHub → `Mdmunnaa/SADKA` → Settings → Secrets and variables → **Actions** → New repository secret:
`BACKUP_DATABASE_URL` (Neon লিংক), `BACKUP_PASSPHRASE` (এনক্রিপশনের গোপন বাক্য — হারালে ব্যাকআপ খোলা যাবে না!),
`R2_ENDPOINT_URL` (= R2_ACCOUNT_ID), `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BACKUP_BUCKET` = `sadka-backups`।
Secrets না দেওয়া পর্যন্ত workflow কিছু না করে সবুজ হয়ে শেষ হয়। ফেরত আনা: `python scripts/db_backup.py --help`।

## খরচ

Workers Paid ($৫/মাস, SellPunch-এর সাথে একই অ্যাকাউন্টে আগেই চালু) — `basic` কন্টেইনার সারাদিন জেগে থাকলেও
অন্তর্ভুক্ত সীমার মধ্যে থাকার কথা। Neon-এর ফ্রি/ক্রেডিট, R2 প্রথম ১০ GB ফ্রি। জাগিয়ে রাখা বন্ধ করতে চাইলে
`KEEP_WARM` = `"false"` (তখন প্রথম ভিজিটরকে কয়েক সেকেন্ড অপেক্ষা করতে হবে)।

## লোকালি পরীক্ষা

```bash
cd cloudflare && npm install && npm run types && npm run check   # TypeScript + wrangler dry-run (Docker লাগে না)
cd .. && python manage.py test
```
