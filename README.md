# সহায়.bd (SADKA)

বাংলাদেশের জন্য ডোনেশন প্ল্যাটফর্ম। এতে আছে ক্যাম্পেইন, বিকাশ/নগদ/রকেটে ম্যানুয়াল দান ও যাচাই, SSLCommerz/aamarPay গেটওয়ে, দাতার অ্যাকাউন্ট ও PDF রসিদ, খরচের হিসাব, ভলান্টিয়ার আইডি কার্ড, ব্লগ, যাকাত ক্যালকুলেটর, রিকারিং সদকা রিমাইন্ডার আর SMS/ইমেইল নোটিফিকেশন।

Django 5.2 LTS · Python 3.11–3.13 · SQLite (ছোট সাইট) অথবা PostgreSQL/MySQL।

সব সেটিংস `.env` ফাইল থেকে আসে। হোস্ট বদলালে বা SMS/পেমেন্ট গেটওয়ে চালু করতে কোড বদলাতে হয় না। কোন সেটিং কী করে, তা `.env.example`-এ ব্যাখ্যা করা আছে।

---

## ১. নিজের কম্পিউটারে চালানো

```bash
python -m venv venv
# Windows: venv\Scripts\activate      Linux/Mac: source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # তারপর .env খুলে DEBUG=True করে দিন
python manage.py migrate
python manage.py createsuperuser
python manage.py setup_roles
python manage.py runserver
```

টেস্ট চালাতে: `python manage.py test` — ৭৫টা টেস্ট আছে, সব পাস করা উচিত।

---

## ২. সার্ভারে প্রথমবার deploy

**মূল হোস্টিং: Cloudflare** (Containers + Neon Postgres + R2) — পুরো ধাপ [`cloudflare/README.md`](cloudflare/README.md)-এ।
সেখানে `main`-এ push করলেই নতুন কোড লাইভ হয়; নিচের ধাপগুলো লাগে না।

অন্য কোনো হোস্টে (VPS, cPanel, PythonAnywhere) মূল ধাপ একই:

```bash
pip install -r requirements.txt
cp .env.example .env               # SECRET_KEY, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, SITE_DOMAIN বসান
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
python manage.py setup_roles       # staff-দের জন্য permission group
python manage.py check --deploy    # শুধু HSTS subdomain/preload-এর ২টা warning থাকলে ঠিক আছে
```

তারপর admin-এ যান → **সাইট সেটিংস**। যোগাযোগের তথ্য আর নতুন ক্যাম্পেইনের ডিফল্ট বিকাশ/নগদ নম্বর বসান। যে তথ্য খালি থাকবে, সেটা সাইটে দেখাবে না।

### ক) VPS (DigitalOcean ইত্যাদি, Ubuntu + nginx + gunicorn)
1. কোড `/home/sohay/app`-এ রাখুন, সেখানে `venv` বানিয়ে উপরের ধাপগুলো চালান।
2. `.env`-এ রাখুন: `USE_X_FORWARDED_PROTO=True` আর `CLIENT_IP_HEADER=HTTP_X_REAL_IP`।
3. `deploy/gunicorn.service` কপি করুন `/etc/systemd/system/sohay.service`-এ, তারপর চালান `sudo systemctl enable --now sohay`।
4. `deploy/nginx.conf` → `/etc/nginx/sites-available/sohay`। তারপর `sudo certbot --nginx -d sohay.bd -d www.sohay.bd` চালালে HTTPS ফ্রি পাবেন।
5. `deploy/crontab.txt`-এর লাইনগুলো `crontab -e`-তে যোগ করুন।

### খ) cPanel (Setup Python App)
1. "Setup Python App"-এ Python 3.10 বা তার বেশি বেছে নিন। Application root হবে manage.py-এর ফোল্ডার, startup file `passenger_wsgi.py`।
2. `deploy/passenger_wsgi.py` কপি করে application root-এ রাখুন।
3. cPanel-এর terminal-এ উপরের ধাপগুলো চালান।
4. cPanel যদি `/media/` ফোল্ডার নিজে serve করতে না পারে, `.env`-এ `SERVE_MEDIA=True` দিন।
5. "Cron Jobs"-এ `deploy/crontab.txt`-এর কমান্ডগুলো যোগ করুন।

### গ) PythonAnywhere
1. Web tab-এর WSGI ফাইলে `config.wsgi`-এর application import করুন।
2. Static files mapping: `/media/` → `/home/<user>/<app>/media`। `/static/` WhiteNoise নিজেই serve করে।
3. `.env`-এ `CLIENT_IP_HEADER=HTTP_X_REAL_IP` দিন।
4. "Tasks" tab-এ দিনে একবার চলার জন্য `send_recurring_reminders` আর `backup_site` সেট করুন।

---

## ৩. পরে যা "শুধু বসিয়ে দিতে" হবে

### SMS গেটওয়ে
যতক্ষণ সেট করা হয়নি, SMS পাঠানো হয় না — শুধু লগ আর admin → **SMS লগ**-এ লেখা থাকে। তাই এখনই সব ফ্লো টেস্ট করা যায়।

প্রোভাইডার ঠিক হলে (BulkSMSBD, Alpha SMS, SSL Wireless, MiMSMS…) তাদের API ডকুমেন্টেশন দেখে `.env`-এ বসান:

```
SMS_BACKEND=http
SMS_API_KEY=...
SMS_SENDER_ID=...
SMS_HTTP_URL=<provider-এর API URL>
SMS_HTTP_PARAMS={"api_key": "{api_key}", "senderid": "{sender_id}", "number": "{to}", "message": "{message}"}
SMS_HTTP_SUCCESS_TEXT=<সফল হলে উত্তরে যে লেখা/কোড আসে>
SMS_NUMBER_FORMAT=880
```

`SMS_HTTP_PARAMS`-এ বাঁ পাশের নামগুলো (`api_key`, `number` …) প্রোভাইডারের ডক অনুযায়ী বদলাবেন। ডান পাশের `{to}`, `{message}` ইত্যাদি কোড নিজে থেকে ভরে দেবে।

সার্ভার রিস্টার্ট করার পর admin থেকে একটা দান verify করুন। দাতার নম্বরে SMS যাবে, আর ফলাফল **SMS লগ**-এ দেখা যাবে।

SMS যায় দুই সময়ে:
- দান verify হলে (বন্ধ করতে `NOTIFY_DONOR_SMS_ON_VERIFY=False`)
- রিকারিং সদকার রিমাইন্ডারে

### পেমেন্ট গেটওয়ে (SSLCommerz / aamarPay)
1. প্রথমে sandbox credential দিয়ে টেস্ট করুন:
   ```
   ACTIVE_PAYMENT_GATEWAY=sslcommerz
   SSLCOMMERZ_STORE_ID=...
   SSLCOMMERZ_STORE_PASSWORD=...
   SSLCOMMERZ_SANDBOX=True
   ```
2. SSLCommerz merchant panel-এ IPN URL দিন: `https://<আপনার-ডোমেইন>/payments/ipn/sslcommerz/`
3. sandbox-এ একটা দান করে দেখুন এটা নিজে থেকেই "যাচাইকৃত" হয় কিনা। তারপর আসল credential বসিয়ে `SSLCOMMERZ_SANDBOX=False` করুন।
4. Credential না থাকলে সাইট নিজে থেকেই ম্যানুয়াল বিকাশ/নগদ ফ্লোতে থাকে।

প্রতিটা পেমেন্ট গেটওয়ের সার্ভারে আবার যাচাই করা হয়। মিলিয়ে দেখা হয় transaction id, অঙ্ক আর কারেন্সি (BDT)। একটা পেমেন্ট দিয়ে কখনো দুইটা দান verify হতে পারে না।

### ইমেইল
ইমেইল লাগে verification link, পাসওয়ার্ড রিসেট, রসিদ আর error alert-এর জন্য। `EMAIL_HOST` ইত্যাদি বসান — Gmail হলে App Password দিতে হবে। তার আগ পর্যন্ত ইমেইল শুধু লগে লেখা থাকে।

### ট্রাস্ট নিবন্ধন হলে
admin → **সাইট সেটিংস**-এ এগুলো বসিয়ে সেভ করুন:
- ট্রাস্টের নাম, রেজিস্ট্রেশন নম্বর, তারিখ, কর্তৃপক্ষ
- প্রশাসনিক খরচের সীমা (%)
- অডিট রিপোর্ট PDF

admin → **ট্রাস্টি বৃন্দ**-এ ট্রাস্টিদের যোগ করুন।

নম্বর বসানোর সাথে সাথে "নিবন্ধন প্রক্রিয়াধীন" লেখাটা সরে যাবে। নিবন্ধন নম্বর তখন দেখাবে পরিচালনা পর্ষদ পাতা, footer আর PDF রসিদে।

---

## ৪. নিয়মিত কাজ (দিনে একবার)

| কমান্ড | কাজ |
|---|---|
| `python manage.py send_recurring_reminders` | যাদের মাসিক/সাপ্তাহিক সদকার সময় হয়েছে, তাদের SMS/ইমেইল পাঠায় |
| `python manage.py backup_site` | ডাটাবেস + ছবি `var/backups/`-এ রাখে, ১৪ দিনের পুরনো ব্যাকআপ মুছে দেয় |
| `python manage.py clearsessions` | পুরনো লগইন সেশন পরিষ্কার করে (সপ্তাহে একবার) |

**ব্যাকআপ অন্য জায়গায় কপি করবেন।** সার্ভার নষ্ট হলে সেই সার্ভারে রাখা ব্যাকআপও হারিয়ে যায়।

---

## ৫. পুরনো ভার্সন থেকে আপডেট করলে

`python manage.py migrate` চালালে আগের ডাটা স্বয়ংক্রিয়ভাবে ঠিক হবে:
- অসম্ভব বড় অঙ্কের ভুয়া দান মুছে যাবে।
- একই TrxID দিয়ে দুইবার verify হওয়া দানের দ্বিতীয়টা আবার "যাচাই বাকি" হবে, সাথে admin নোট থাকবে।
- সব ক্যাম্পেইনের "সংগৃহীত" অঙ্ক নতুন করে হিসাব হবে।

পুরনো অ্যাকাউন্টের দানগুলো এখন ইমেইল যাচাইয়ের পর ড্যাশবোর্ডে আসবে। চাইলে admin → ডোনার প্রোফাইল → **"ইমেইল যাচাইকৃত হিসেবে চিহ্নিত করুন"** দিয়ে হাতে করে দিতে পারেন।

পুরনো `/donation/success/<নম্বর>/` লিংক আর কাজ করবে না। নতুন লিংকে নম্বরের বদলে এলোমেলো UUID থাকে।

বিস্তারিত পরিবর্তনের তালিকা: [CHANGES.md](CHANGES.md)
