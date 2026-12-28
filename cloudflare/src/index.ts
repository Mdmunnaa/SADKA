/**
 * সহায়.bd (SADKA) — Cloudflare Worker
 *
 * সব রিকোয়েস্ট একটা Django কন্টেইনারে (SadkaApp) পাঠায়।
 * - ড্যাশবোর্ডের Variables & Secrets-এ যা দেবেন (SECRET_KEY, DATABASE_URL, R2_... ইত্যাদি),
 *   সব কন্টেইনারে environment variable হিসেবে যায়।
 * - /media/... (আপলোড করা ছবি, রসিদ, অডিট রিপোর্ট) সরাসরি R2 বাকেট (MEDIA) থেকে দেয় — কন্টেইনার খাটে না,
 *   বাকেটও পাবলিক করতে হয় না।
 * - /static/ ফাইল Cloudflare-এর cache-এ রাখে।
 * - KEEP_WARM = "true" হলে প্রতি ৫ মিনিটে /healthz/ ছুঁয়ে যায়, তাই সার্ভার ঘুমায় না।
 * - দিনে একবার (সকাল ১০টা, বাংলাদেশ) /internal/cron/daily/ — নিয়মিত সদকার রিমাইন্ডার, পুরনো সেশন মোছা।
 *   চাবি CRON_SECRET (না দিলে DATABASE_URL থেকে বানানো — derivedSecret)।
 * - DATABASE_URL Secret দেওয়ার আগ পর্যন্ত "শীঘ্রই আসছে" পাতা, কন্টেইনার চালু হয় না।
 * - নিজের ডোমেইন বসালে (PRIMARY_HOST) http → https আর www → মূল ঠিকানায় পাঠায়।
 * - কন্টেইনারের সাথে সংযোগ হঠাৎ কেটে গেলে পাতা খোলার অনুরোধ নিজে আবার পাঠায় (src/retry.ts)।
 */
import { Container, getContainer, type StopParams } from '@cloudflare/containers';
import { sendWithRetry } from './retry';

// Env টাইপ wrangler.jsonc থেকে বানানো (npm run types → worker-configuration.d.ts)

/**
 * কন্টেইনারের env: আগে এই সাইটের Cloudflare-উপযোগী ডিফল্ট, তারপর ড্যাশবোর্ডের Variables/Secrets
 * (লেখা/string মানগুলো; বাইন্ডিং APP, MEDIA বাদ)। শেষের তিনটা সবসময় এই মানেই থাকে।
 */
function appEnv(env: Env): Record<string, string> {
	const vars: Record<string, string> = {
		DEBUG: 'False',
		// কন্টেইনারের নিজের ডিস্ক অস্থায়ী — ক্যাশ ডাটাবেসে (Neon), সব কন্টেইনার একই ক্যাশ দেখে
		CACHE_BACKEND: 'db',
		// দাতার আসল IP — Worker নিচে X-Real-IP-এ বসিয়ে দেয় (বাইরের কেউ বদলাতে পারে না)
		CLIENT_IP_HEADER: 'HTTP_X_REAL_IP',
	};
	for (const [name, value] of Object.entries(env as unknown as Record<string, unknown>)) {
		if (typeof value === 'string') vars[name] = value;
	}
	vars.CLOUDFLARE_CONTAINER = 'True';
	vars.USE_X_FORWARDED_PROTO = 'True';
	vars.PORT = '8080';
	return vars;
}

export class SadkaApp extends Container<Env> {
	defaultPort = 8080;
	// কোনো রিকোয়েস্ট না এলে ১৫ মিনিট পর ঘুমায় (KEEP_WARM চালু থাকলে ঘুমায় না)
	sleepAfter = '15m';
	// চালু হয়েছে কিনা এই ঠিকানায় দেখে (Django-র /healthz/, ডাটাবেস ছোঁয় না)
	pingEndpoint = 'localhost/healthz/';
	envVars = appEnv(this.env);

	// কন্টেইনার কখন চালু/বন্ধ হলো, কেন — Observability-র লগে। exitCode 137 = মেমরি ফুরিয়ে বা জোর করে বন্ধ
	override onStart(): void {
		console.log(JSON.stringify({ event: 'container_started' }));
	}

	override onStop(params: StopParams): void {
		console.log(JSON.stringify({ event: 'container_stopped', exitCode: params.exitCode, reason: params.reason }));
	}
}

/**
 * Secret যা আলাদা করে দেওয়া হয়নি (CRON_SECRET), সেটা DATABASE_URL থেকে বানানো — HMAC-SHA256।
 * Django-ও হুবহু একই হিসাব করে (config/settings.py → derived_secret), তাই দুই দিক একই মান পায়।
 */
async function derivedSecret(env: Env, purpose: string): Promise<string> {
	const url = (secretOf(env, 'DATABASE_URL') || '').trim();
	if (!url) return '';
	const enc = new TextEncoder();
	const key = await crypto.subtle.importKey('raw', enc.encode(url), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
	const sig = await crypto.subtle.sign('HMAC', key, enc.encode(`sadka:${purpose}`));
	return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

function secretOf(env: Env, name: string): string | undefined {
	const value = (env as unknown as Record<string, unknown>)[name];
	return typeof value === 'string' && value.trim() ? value : undefined;
}

/** DATABASE_URL Secret দেওয়ার আগ পর্যন্ত কন্টেইনার চালু না করে এই পাতা (চালু করলে ডাটাবেস ছাড়া ভেঙে পড়ত) */
function setupPending(): Response {
	const html = '<!doctype html><html lang="bn"><head><meta charset="utf-8">'
		+ '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
		+ '<title>সহায়.bd — শীঘ্রই আসছে</title><style>'
		+ 'body{font-family:"Hind Siliguri",system-ui,sans-serif;background:#F0F7F4;color:#0F172A;margin:0;min-height:100vh;'
		+ 'display:flex;align-items:center;justify-content:center;padding:16px;box-sizing:border-box}'
		+ '.box{max-width:440px;background:#fff;border:1px solid #D1E7DD;border-radius:20px;padding:28px 22px;text-align:center}'
		+ 'h1{font-size:22px;margin:0 0 10px}p{color:#475569;line-height:1.7;margin:0 0 8px}.en{font-size:13px;color:#94A3B8}'
		+ '</style></head><body><main class="box"><h1>সহায়.bd</h1>'
		+ '<p>সাইটটি চালু হওয়ার শেষ ধাপে আছে। একটু পরে আবার আসুন।</p>'
		+ '<p class="en">The site is being set up. Please check back soon.</p></main></body></html>';
	return new Response(html, {
		status: 503,
		headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Retry-After': '300', 'X-Robots-Tag': 'noindex' },
	});
}

function hostOf(value: string): string {
	return value.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/[/:].*$/, '');
}

// wrangler.jsonc-এর triggers.crons-এর সাথে হুবহু মিলতে হবে
const DAILY_CRON = '0 4 * * *'; // ০৪:০০ UTC = সকাল ১০টা বাংলাদেশ

/**
 * Secrets-এর একটা ছোট ছাপ (hash)। চালু কন্টেইনার পুরনো Secrets নিয়েই চলতে থাকে, তাই ড্যাশবোর্ডে কোনো Secret
 * বদলালে নামটাও বদলে যায় → নতুন Secrets নিয়ে নতুন কন্টেইনার চালু হয়; পুরনোটা ট্রাফিক না পেয়ে ১৫ মিনিটে ঘুমায়।
 */
let envStamp: string | undefined;
async function stampOf(env: Env): Promise<string> {
	if (envStamp) return envStamp;
	const vars = appEnv(env);
	const text = JSON.stringify(Object.keys(vars).sort().map((name) => [name, vars[name]]));
	const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
	envStamp = [...new Uint8Array(digest)].slice(0, 6).map((b) => b.toString(16).padStart(2, '0')).join('');
	return envStamp;
}

/** সব ট্রাফিক একটা কন্টেইনারে */
async function app(env: Env) {
	return getContainer(env.APP, `main-${await stampOf(env)}`);
}

/**
 * /media/<নাম> — R2 বাকেট থেকে সরাসরি। Django ফাইলের নাম বাকেটে যে key-তে রাখে, লিংকেও সেই নাম
 * (core/storage.py)। ভিডিও/PDF-এর Range রিকোয়েস্ট আর ETag (304) দুটোই চলে।
 */
async function serveMedia(request: Request, env: Env, url: URL): Promise<Response> {
	if (request.method !== 'GET' && request.method !== 'HEAD') {
		return new Response('Method Not Allowed', { status: 405, headers: { Allow: 'GET, HEAD' } });
	}
	let key: string;
	try {
		key = decodeURIComponent(url.pathname.slice('/media/'.length));
	} catch {
		return new Response('Not Found', { status: 404 });
	}
	if (!key || key.endsWith('/') || key.split('/').some((part) => part === '..' || part === '.')) {
		return new Response('Not Found', { status: 404 });
	}

	const object = await env.MEDIA.get(key, { range: request.headers, onlyIf: request.headers });
	if (object === null) {
		return new Response('Not Found', { status: 404, headers: { 'Cache-Control': 'no-store' } });
	}

	const headers = new Headers();
	object.writeHttpMetadata(headers);
	headers.set('ETag', object.httpEtag);
	headers.set('Accept-Ranges', 'bytes');
	// নাম বদলায় না (একই নামে নতুন ফাইল এলে Django নামে অক্ষর যোগ করে), তাই এক দিন ব্রাউজারে রাখা নিরাপদ
	headers.set('Cache-Control', 'public, max-age=86400');
	headers.set('X-Content-Type-Options', 'nosniff');
	// আপলোড করা ফাইলে স্ক্রিপ্ট চললেও সাইটের কুকি/পাতা ছুঁতে পারবে না
	headers.set('Content-Security-Policy', "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox");

	// onlyIf মিলল না (If-None-Match ইত্যাদি) → body নেই
	if (!('body' in object)) {
		return new Response(null, { status: 304, headers });
	}
	let status = 200;
	if (object.range && 'offset' in object.range) {
		const offset = object.range.offset ?? 0;
		const length = object.range.length ?? object.size - offset;
		headers.set('Content-Range', `bytes ${offset}-${offset + length - 1}/${object.size}`);
		headers.set('Content-Length', String(length));
		status = request.headers.has('Range') ? 206 : 200;
	} else {
		headers.set('Content-Length', String(object.size));
	}
	return new Response(request.method === 'HEAD' ? null : object.body, { status, headers });
}

async function toContainer(request: Request, env: Env, ctx: ExecutionContext, url: URL): Promise<Response> {
	const headers = new Headers(request.headers);
	// Django যেন বোঝে রিকোয়েস্ট https আর দাতার আসল IP কোনটা (বাইরে থেকে পাঠানো মান মুছে Cloudflare-এরটা)
	headers.set('X-Forwarded-Proto', url.protocol.replace(':', ''));
	headers.set('X-Forwarded-Host', url.host);
	headers.delete('X-Real-IP');
	const ip = request.headers.get('CF-Connecting-IP');
	if (ip) {
		headers.set('X-Real-IP', ip);
		headers.set('X-Forwarded-For', ip);
	}
	const forwarded = new Request(request, { headers });

	// /static/ (CSS, JS, লোগো): নামেই সংস্করণ থাকে, তাই Cloudflare-এর cache থেকে দেওয়া নিরাপদ
	const cacheable = request.method === 'GET' && url.pathname.startsWith('/static/');
	if (cacheable) {
		const cached = await caches.default.match(request);
		if (cached) return cached;
	}

	// প্রতিবার নতুন stub — Durable Object নিজে নতুন করে চালু হলে (deploy) পুরনো stub আর কাজ করে না
	const response = await sendWithRetry(async (req) => (await app(env)).fetch(req), forwarded);

	if (cacheable && response.status === 200) {
		ctx.waitUntil(caches.default.put(request, response.clone()));
	}
	return response;
}

export default {
	async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
		const url = new URL(request.url);
		const host = url.hostname.toLowerCase();
		const primary = hostOf(env.PRIMARY_HOST || '');

		// http:// → https:// (একই ঠিকানা; www হলে মূল ঠিকানায়)
		if (url.protocol === 'http:' && host !== 'localhost' && host !== '127.0.0.1') {
			const toHost = primary && host === `www.${primary}` ? primary : url.host;
			const target = `https://${toHost}${url.pathname}${url.search}`;
			return Response.redirect(target, request.method === 'GET' || request.method === 'HEAD' ? 301 : 308);
		}

		// www.<ডোমেইন> → <ডোমেইন> (Google-এ দুই কপি না)
		if (primary && host === `www.${primary}`) {
			const target = `https://${primary}${url.pathname}${url.search}`;
			return Response.redirect(target, request.method === 'GET' || request.method === 'HEAD' ? 301 : 308);
		}

		if (url.pathname.startsWith('/media/')) return serveMedia(request, env, url);

		if (!secretOf(env, 'DATABASE_URL')) return setupPending();

		return toContainer(request, env, ctx, url);
	},

	async scheduled(controller: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
		const host = hostOf(env.PRIMARY_HOST || '') || 'localhost';
		if (!secretOf(env, 'DATABASE_URL')) return; // সেটআপ শেষ হয়নি — কন্টেইনার চালু করার মানে নেই

		if (controller.cron === DAILY_CRON) {
			const secret = secretOf(env, 'CRON_SECRET') || (await derivedSecret(env, 'cron'));
			ctx.waitUntil(
				(await app(env))
					.fetch(
						new Request(`https://${host}/internal/cron/daily/`, {
							method: 'POST',
							headers: { 'X-Forwarded-Proto': 'https', 'X-Cron-Secret': secret },
						}),
					)
					.then(async (res) => console.log('daily cron', res.status, await res.text())),
			);
			return;
		}

		if ((env.KEEP_WARM ?? 'true') !== 'true') return;
		ctx.waitUntil(
			(await app(env))
				.fetch(new Request(`https://${host}/healthz/`, { headers: { 'X-Forwarded-Proto': 'https' } }))
				.then(async (res) => {
					if (res.status !== 200) console.log('keep-warm', res.status);
					await res.body?.cancel();
				}),
		);
	},
} satisfies ExportedHandler<Env>;
