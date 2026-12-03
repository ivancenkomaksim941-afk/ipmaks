import os, time, html, json, io
import aiohttp
from aiohttp import web
from telegram import Update, ReplyKeyboardMarkup, InputFile
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

TOKEN = os.getenv("BOT_TOKEN")
DB_FILE = "data.json"

def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "domain": os.getenv("RENDER_EXTERNAL_URL", "https://onrender.com"),
        "admin_id": None,
        "pages": {},
        "logs": []
    }

def save_db():
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(STATE, f, ensure_ascii=False, indent=2)

STATE = load_db()
STEP = {}
DRAFT = {}

MENU = ReplyKeyboardMarkup(
    [["🔗 Создать ссылку", "🆔 Мой ID"], ["👑 Админ-панель"]],
    resize_keyboard=True
)

FIRST_CSS = """
body{font-family:sans-serif;background:#0f172a;color:#f8fafc;display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;padding:16px}
.card{background:#1e293b;padding:24px;border-radius:16px;max-width:420px;width:100%;box-shadow:0 10px 25px rgba(0,0,0,.4)}
h2{margin-top:0;color:#38bdf8}
.notice{background:#334155;padding:12px;border-radius:10px;font-size:13px;color:#cbd5e1;margin:16px 0}
button{width:100%;padding:22px 20px;background:#22c55e;border:none;border-radius:14px;color:#fff;font-size:20px;font-weight:bold;cursor:pointer}
"""

async def get_geo(ip: str):
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"http://ip-api.com{ip}?lang=ru", timeout=5) as resp:
                data = await resp.json()
                if data.get("status") == "success":
                    country = data.get("country", "Неизвестно")
                    region = data.get("regionName", "Неизвестно")
                    city = data.get("city", "Неизвестно")
                    isp = data.get("isp", "Неизвестно")
                    return f"{country}, {region}, г. {city} (Провайдер: {isp})"
    except Exception:
        pass
    return "Не удалось определить"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if STATE["admin_id"] is None:
        STATE["admin_id"] = uid
        save_db()
    STEP.pop(uid, None)
    await update.message.reply_text(
        f"Привет, {html.escape(update.effective_user.first_name or 'друг')}! 👋\n"
        "Добро пожаловать в <b>IPmaks</b>.\n\n"
        "Выбирай действие в меню ниже 👇",
        reply_markup=MENU,
        parse_mode="HTML"
    )

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(
        f"🆔 <b>Твой Telegram ID:</b> <code>{uid}</code>",
        reply_markup=MENU,
        parse_mode="HTML"
    )

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = (update.message.text or "").strip()
    if STATE["admin_id"] is None:
        STATE["admin_id"] = uid
        save_db()

    if text == "🆔 Мой ID":
        return await myid(update, context)

    if text == "🔗 Создать ссылку":
        STEP[uid] = "title"
        DRAFT[uid] = {}
        return await update.message.reply_text(
            "📝 <b>Шаг 1 из 2.</b>\nВведите <b>заголовок статьи</b> (он отобразится в превью ссылки и на первом экране):",
            parse_mode="HTML"
        )

    if text == "👑 Админ-панель":
        if uid != STATE["admin_id"]:
            return await update.message.reply_text("⛔ Доступ только для администратора.")
        last = STATE["logs"][-1] if STATE["logs"] else "пока нет"
        return await update.message.reply_text(
            f"👑 <b>Админ-панель IPmaks</b>\n\n"
            f"🌐 Постоянный домен:\n<code>{html.escape(STATE['domain'])}</code>\n\n"
            f"📊 Всего подтверждённых переходов: <b>{len(STATE['logs'])}</b>\n"
            f"🕒 Последний лог: {html.escape(last)}",
            parse_mode="HTML"
        )

    step = STEP.get(uid)
    if step == "title":
        DRAFT[uid]["title"] = text
        STEP[uid] = "body"
        return await update.message.reply_text(
            "📄 <b>Шаг 2 из 2.</b>\nТеперь введите <b>основной текст статьи</b>:",
            parse_mode="HTML"
        )

    if step == "body":
        code_id = str(int(time.time()))[-6:]
        STATE["pages"][code_id] = {
            "owner": uid,
            "title": DRAFT[uid]["title"],
            "body": text
        }
        save_db()
        STEP.pop(uid, None)
        link = f"{STATE['domain'].rstrip('/')}/p/{code_id}"
        t_esc = html.escape(STATE["pages"][code_id]["title"])
        return await update.message.reply_text(
            f"📌 <b>Заголовок:</b> {t_esc}\n🔗 <b>Ссылка:</b> {link}",
            parse_mode="HTML"
        )

async def set_domain(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != STATE["admin_id"] or not context.args:
        return
    STATE["domain"] = context.args[0].rstrip("/")
    save_db()
    await update.message.reply_text(f"✅ Домен обновлён: <code>{html.escape(STATE['domain'])}</code>", parse_mode="HTML")

def get_page(cid):
    page = STATE["pages"].get(cid)
    if not page and STATE["pages"]:
        last_key = list(STATE["pages"].keys())[-1]
        page = STATE["pages"][last_key]
        cid = last_key
    if not page:
        page = {"title": "Статья", "body": "Текст статьи."}
    return cid, page

async def web_page(request):
    cid, page = get_page(request.match_info.get("cid", ""))
    t = html.escape(page["title"])
    desc = html.escape(page.get("body", "")[:140]).replace("\n", " ")
    html_doc = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta property="og:title" content="{t}">
    <meta property="og:description" content="{desc}">
    <meta property="og:type" content="article">
    <title>{t}</title><style>{FIRST_CSS}</style></head>
    <body><div class="card"><h2>{t}</h2>
    <form method="post" action="/confirm/{cid}"><button type="submit">Войти, прочитать статью</button></form></div></body></html>"""
    return web.Response(text=html_doc, content_type="text/html")

async def web_confirm(request):
    cid, page = get_page(request.match_info.get("cid", ""))
    ip = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote
    ua = request.headers.get("User-Agent", "Неизвестно")
    t_now = time.strftime("%Y-%m-%d %H:%M:%S")
    geo = await get_geo(str(ip))

    STATE["logs"].append(f"{ip} | {geo} ({t_now})")
    save_db()

    target_id = page.get("owner") or STATE["admin_id"]
    title = page.get("title", "Без названия")
    if target_id:
        report_text = (
            f"🔔 Новое подтверждённое согласие!\n\n"
            f"Статья: {title}\n"
            f"IP-адрес: {ip}\n"
            f"Регион / область: {geo}\n"
            f"Устройство: {ua}\n"
            f"Время: {t_now}\n"
        )
        file_obj = io.BytesIO(report_text.encode("utf-8"))
        await request.app["bot"].send_document(
            chat_id=target_id,
            document=InputFile(file_obj, filename=f"report_{cid}.txt"),
            caption=(
                f"🔔 <b>Новое подтверждённое согласие!</b>\n\n"
                f"📄 Статья: <b>{html.escape(title)}</b>\n"
                f"🌐 IP: <code>{html.escape(str(ip))}</code>\n"
                f"📍 Локация: <b>{html.escape(geo)}</b>"
            ),
            parse_mode="HTML"
        )

    b = html.escape(page.get("body", "")).replace("\n", "<br>")
    result_doc = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{html.escape(title)}</title>
    <style>body{{font-family:sans-serif;background:#ffffff;color:#111111;margin:0;padding:24px;line-height:1.6;font-size:18px}}
    .content{{max-width:680px;margin:0 auto}}</style></head>
    <body><div class="content">{b}</div></body></html>"""
    return web.Response(text=result_doc, content_type="text/html")

async def post_init(app: Application):
    ext_url = os.getenv("RENDER_EXTERNAL_URL")
    if ext_url:
        STATE["domain"] = ext_url.rstrip("/")
        save_db()
    wapp = web.Application()
    wapp["bot"] = app.bot
    wapp.router.add_get("/", web_page)
    wapp.router.add_get("/p/{cid}", web_page)
    wapp.router.add_post("/confirm/{cid}", web_confirm)
    wapp.router.add_post("/confirm/", web_confirm)
    runner = web.AppRunner(wapp)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Веб-сервер запущен на порту {port}!")

def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN")
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CommandHandler("domain", set_domain))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    print("IPmaks запущен!")
    app.run_polling(poll_interval=0.2, drop_pending_updates=True)

if __name__ == "__main__":
    main()
    
