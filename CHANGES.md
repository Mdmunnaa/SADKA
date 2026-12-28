# Cloudflare-এ লাইভ করার প্রস্তুতি (২৮ ডিসেম্বর ২০২৬)

সাইট এখন Cloudflare Containers-এ চলে (SellPunch-এর মতো): Worker → Django কন্টেইনার → Neon Postgres, ছবি/রসিদ R2-তে।
ধাপগুলো: `cloudflare/README.md`। মোট টেস্ট ৭৫টা (SQLite আর PostgreSQL দুটোতেই পাস)।

| কী | ফাইল |
|---|---|
| Worker: রিকোয়েস্ট কন্টেইনারে, `/media/` সরাসরি R2 থেকে, `/static/` cache, জাগিয়ে রাখা, রোজের cron, সংযোগ কাটলে আবার চেষ্টা | `cloudflare/` |
| কন্টেইনার ইমেজ আর চালুর স্ক্রিপ্ট (migrate → ক্যাশ টেবিল → রোল → প্রথম অ্যাডমিন → gunicorn) | `Dockerfile`, `deploy/container-start.sh` |
| Neon (PgBouncer-উপযোগী), ডাটাবেসে ক্যাশ, R2 স্টোরেজ, Cloudflare-এর ঠিকানা/হেডার, `PRIMARY_HOST` | `config/settings.py`, `core/storage.py` |
| `/healthz/` আর গোপন চাবিওয়ালা `/internal/cron/daily/` (রিমাইন্ডার + পুরনো সেশন মোছা) | `core/views.py` |
| শেল ছাড়াই প্রথম অ্যাডমিন (`DJANGO_SUPERUSER_EMAIL/PASSWORD`) | `core/management/commands/ensure_admin.py` |
| SMS Gateway BD (চাবি দিলেই চালু) | `core/sms/smsgatewaybd.py` |
| ভলান্টিয়ার আইডি কার্ডের ছবি R2 থেকেও পড়ে | `campaigns/id_card.py` |
| ভাষা বাছাইয়ে Cloudflare-এর দেশ-হেডার (GeoIP ডাটাবেস লাগে না) | `config/middleware.py` |
| রোজ রাতে এনক্রিপ্ট করা ডাটাবেস ব্যাকআপ R2-তে | `scripts/db_backup.py`, `.github/workflows/db-backup.yml` |

---

# পরিবর্তনের তালিকা — রিভিউ রিপোর্টের ফিক্স (২২ অক্টোবর ২০২৬)

রিভিউ রিপোর্টের ১৭টা "যাচাইকৃত" সমস্যার প্রতিটার জন্য এখন একটা করে অটোমেটেড টেস্ট আছে। মোট টেস্ট ৬৫টা — চালাতে `python manage.py test`।

## নিরাপত্তা

| সমস্যা | কী করা হলো | মূল ফাইল |
|---|---|---|
| বড় অঙ্ক দিলে admin ক্র্যাশ | `DonationForm`-এ ১০–১০,০০,০০০ সীমা (`.env` থেকে বদলানো যায়)। `nan`/`inf`/বাংলা অঙ্ক সব সামলায়। পুরনো ভুয়া row migration-এ মুছে যায় | `donations/forms.py`, migration `0003` |
| অন্যের ইমেইলে অ্যাকাউন্ট খুলে তার দান/রসিদ দেখা | Donation-এ `user` FK। ড্যাশবোর্ড ও রসিদ এখন শুধু নিজের অ্যাকাউন্টের দান দেখায়। ইমেইল ভেরিফাই করার পর তবেই guest হিসেবে করা দান যুক্ত হয়। লগইন অবস্থায় অন্যের ইমেইল দিয়ে দান করা যায় না | `accounts/views.py`, `accounts/tokens.py`, `donations/services.py` |
| ক্রমিক নম্বর দিয়ে সবার দান দেখা | URL-এ এখন UUID (`/donation/<uuid>/`)। শুধু যে ব্রাউজার থেকে দান হয়েছে সেটা (বা staff) দেখতে পারে। ভেরিফাই না হওয়া দানের share card-এ "যাচাই চলছে" লেখা থাকে। কার্ড cache হয় | `donations/views.py`, `donations/share_card.py` |
| SSLCommerz-এ val_id দিয়ে অন্য দান ভেরিফাই | `tran_id` ও BDT মিলিয়ে দেখা হয়। `gateway_val_id` unique, তাই এক পেমেন্ট দুইবার কাজ করে না। aamarPay-তে `mer_txnid` মেলানো হয়। ম্যানুয়াল দান গেটওয়ে দিয়ে ভেরিফাই করা যায় না | `donations/gateways/*.py` |
| লগইনের পর open redirect | `safe_redirect_target()` — শুধু নিজের সাইটের লিংকে ফেরত যায় | `config/security_utils.py` |
| X-Forwarded-For দিয়ে rate limit এড়ানো | ডিফল্টে `REMOTE_ADDR` ব্যবহার হয়। proxy থাকলে `CLIENT_IP_HEADER`/`NUM_PROXIES` দিয়ে সেট করতে হয়। cache এখন সব worker-এ shared (file/Redis) | `config/security_utils.py`, `config/settings.py` |
| DEBUG ডিফল্ট True, SECRET_KEY fallback | DEBUG ডিফল্ট False। প্রোডাকশনে SECRET_KEY না থাকলে সাইট চালুই হয় না। HTTPS redirect, HSTS, secure cookie যোগ হয়েছে। `check --deploy`-এ এখন শুধু ২টা ঐচ্ছিক HSTS warning থাকে | `config/settings.py` |
| দুর্বল পাসওয়ার্ড, brute force | Django-র password validator (কমপক্ষে ৮ অক্ষর)। ১৫ মিনিটে IP প্রতি ২০টা আর অ্যাকাউন্ট প্রতি ৮টা ভুল চেষ্টার পর লক — donor login ও admin login দুটোতেই | `accounts/views.py`, `config/urls.py` |
| PDF-এ markup injection | সব ইউজার-লেখা `escape()` করা হয় — রসিদ, অডিট রিপোর্ট | `accounts/receipt.py`, `campaigns/audit_report.py` |
| CSV formula injection | `csv_safe()` ব্যবহার হয়। Excel-এ বাংলা ঠিক দেখাতে UTF-8 BOM যোগ হয়েছে | `core/utils.py` |
| NID সবাই দেখে | admin-এ শুধু "ভলান্টিয়ারের পূর্ণ NID দেখতে পারবে" permission থাকলে পুরো NID দেখায়, বাকিরা শেষ ৪ ডিজিট দেখে। NID-এর ১০/১৩/১৭ ডিজিট যাচাই হয়। পাবলিক verify পেজে শুধু অনুমোদিত ভলান্টিয়ার দেখায় | `campaigns/admin.py`, `campaigns/forms.py` |
| ব্লগ HTML (`\|safe`) | সেভের সময় `nh3` দিয়ে sanitize হয়। অনুবাদ করা লেখাও escape হয় | `blog/sanitize.py`, `blog/models.py` |
| GET দিয়ে logout, স্প্যাম সুরক্ষাহীন ফর্ম | logout এখন POST-only। রেজিস্ট্রেশন, রিকারিং ফর্ম ও পাসওয়ার্ড রিসেটে honeypot + rate limit আছে। timestamp এখন signed, তাই জাল করা যায় না | `config/spam_protection.py` |

## বাগ

| সমস্যা | কী করা হলো |
|---|---|
| raised_amount আটকে থাকে | `status` এখন একমাত্র সত্য, `is_verified` নিজে থেকে মেলে। `post_save`/`post_delete` signal প্রতিবার আগের ও নতুন দুই ক্যাম্পেইনের যোগফল নতুন করে হিসাব করে (bulk delete-সহ) |
| বন্ধ ক্যাম্পেইনে দান | `is_accepting_donations` = active/urgent এবং deadline পার হয়নি। বাটনগুলো লুকানো থাকে, সার্ভারও দান ফিরিয়ে দেয়। paused ক্যাম্পেইন সবার জন্য 404 |
| একই TrxID দুই দানে | DB-তে unique constraint। ফর্মে আগে থেকে চেক হয়। admin-এ ⚠ চিহ্ন, "একই TrxID" ফিল্টার, আর bulk verify ডুপ্লিকেট এড়িয়ে যায় |
| ইমেইলের বড়-ছোট হাতের অক্ষর | সব জায়গায় lowercase করা হয় |
| UTC তারিখ | `timezone.localdate()`/`localtime()` — deadline, ড্যাশবোর্ড, রসিদ, অডিট সব জায়গায় |
| "নির্ধারিত" ব্লগ প্রকাশ হয় না | `scheduled` স্ট্যাটাসের পোস্ট সময় হলে প্রকাশ হয়। সময় না দিলে admin সেভ করতে দেয় না |
| admin slug-এ কার-চিহ্ন মুছে যায় | `prepopulated_fields` সরানো হয়েছে। slug খালি রাখলে সঠিক বাংলা slug তৈরি হয় |
| `?category=abc`-এ 500 | ভুল ফিল্টার উপেক্ষা করা হয় |
| ভলান্টিয়ার ফর্ম দুবার সাবমিটে 500 | IntegrityError ধরা হয়। আইডি তৈরিতে retry হয়। ভুল হলে ফর্মের লেখা মুছে যায় না |
| যেকোনো payment_method সেভ | ফর্ম যাচাই করে (শুধু বিকাশ/নগদ/রকেট) |
| "দাতা" = দানের সংখ্যা | এখন আলাদা মানুষ গোনা হয় (অ্যাকাউন্ট/ফোন/ইমেইল দিয়ে) |
| error চুপচাপ গিলে ফেলা | `logger.exception`। `ADMINS` দিলে error ইমেইলে আসে |

## নতুন যা যোগ হয়েছে

- **SMS লেয়ার** (`core/sms/`) — প্রায় সব বাংলাদেশি প্রোভাইডারের সাথে `.env` দিয়ে কাজ করে। প্রতিটা SMS admin-এর **SMS লগ**-এ থাকে।
- **নোটিফিকেশন** — দান verify হলে দাতা SMS পান, আর ইমেইলে PDF রসিদ সংযুক্ত থাকে (একবারই)।
- **রিকারিং রিমাইন্ডার** — `send_recurring_reminders` কমান্ড, সাথে আনসাবস্ক্রাইব লিংক।
- **সাইট সেটিংস ও ট্রাস্টি** — admin থেকে এডিট করা যায়। placeholder-এর বদলে "নিবন্ধন প্রক্রিয়াধীন" দেখায়।
- **খরচের হিসাব** — `Expense` মডেল। ক্যাম্পেইন পাতায় রশিদসহ ট্যাব, transparency পাতায় মোট আয়/ব্যয়/অবশিষ্ট।
- **অ্যাকাউন্ট** — ইমেইল ভেরিফিকেশন, পাসওয়ার্ড রিসেট, অ্যাকাউন্ট মোছা (দানের হিসাব নাম-পরিচয় ছাড়া রাখা হয়)।
- **Admin** — bulk verify/reject, কে কখন verify করেছে, admin নোট। শুধু superuser দান মুছতে পারে। `setup_roles` দিয়ে ৪টা staff group। admin URL `.env` দিয়ে বদলানো যায়।
- **ব্যাকআপ** — `backup_site` কমান্ড (ডাটাবেস + ছবি, ১৪ দিন রাখে)।
- **Deploy** — যেকোনো হোস্টে চলে: `DATABASE_URL`, WhiteNoise, `deploy/`-এ VPS/cPanel/cron নমুনা, GitHub Actions-এ টেস্ট।

## পারফরম্যান্স

- ক্যাম্পেইন লিস্টে query ১৩টা থেকে ৩টায় নেমেছে (annotate + select_related)। হোমের পরিসংখ্যান আর navbar-এর general fund ৫ মিনিট cache হয়।
- Donation-এ ৪টা index যোগ হয়েছে।
- navbar লোগো ৪৬৪ KB থেকে ১১ KB হয়েছে।
- অডিট PDF-এর লেজার ১৫০০ লাইনে থামে, পুরো তালিকা CSV-তে পাওয়া যায়।

## রিপো

- `requirements.txt`-এ exact version (Django 5.2 LTS)।
- `.gitignore` আর `.env.example` যোগ হয়েছে। আগে commit হয়ে যাওয়া `__pycache__` মুছে ফেলা হয়েছে।
- কাজে না লাগা টেমপ্লেট মুছে ফেলা হয়েছে: `donations/donate.html`, `pages/*`।
- `uslug` converter এখন শুধু এক জায়গায় register হয়।

## যা এখনো করা হয়নি (ইচ্ছাকৃত)

- **admin 2FA** — ভুল সেটআপ হলে নিজেরাই লক-আউট হওয়ার ঝুঁকি আছে। admin URL বদলানো আর লগইন rate limit দিয়ে আপাতত সুরক্ষা আছে। চাইলে পরে django-otp যোগ করা যাবে।
- **English ভার্সনে কিছু লেখা বাংলাই থাকে** — Python কোডের flash message আর terms/privacy/faq-এর লেখা। এগুলো `gettext`-এ মুড়িয়ে অনুবাদ করতে হবে।
- **ফন্ট** — Google Fonts-এর ৩টা পরিবার আর লোকাল ফন্ট আগের মতোই আছে, কমানো যায়।
- **WeasyPrint** — বড় অডিট PDF দ্রুত করতে পরে ভাবা যায়।
