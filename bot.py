# -*- coding: utf-8 -*-
"""
⚽ ربات کوییز فوتبال تلگرام
سوالات چهارگزینه‌ای فوتبال (بازیکن‌ها، تیم‌ها، جام‌ها) در سه سطح آسان / متوسط / سخت
قابل استفاده در گروه‌ها و چت خصوصی — آماده‌ی دیپلوی روی Railway

متغیرهای محیطی (Environment Variables):
  BOT_TOKEN     (الزامی) توکن ربات از BotFather
  QUIZ_TIME     (اختیاری) مهلت پاسخ به هر سوال به ثانیه — پیش‌فرض 30
  REVEAL_DELAY  (اختیاری) مکث بعد از نمایش جواب به ثانیه — پیش‌فرض 3
  FEEDBACK_TTL  (اختیاری) حذف خودکار پیام بازخورد بعد از چند ثانیه — پیش‌فرض 6
"""

import logging
import os
import random
import string
from collections import defaultdict

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

from questions import QUESTIONS

# ---------------------------------------------------------------- تنظیمات
TOKEN = os.getenv("BOT_TOKEN", "").strip()
QUESTION_TIME = int(os.getenv("QUIZ_TIME", "10"))      # مهلت پاسخ (ثانیه)
REVEAL_DELAY = int(os.getenv("REVEAL_DELAY", "15"))     # مکث بعد از اتمام مهلت سوال تا سوال بعد (ثانیه)
NEXT_AFTER_FIRST = int(os.getenv("NEXT_AFTER_FIRST", "2"))  # فاصله بعد از اولین پاسخ تا سوال بعدی (ثانیه)
FEEDBACK_TTL = int(os.getenv("FEEDBACK_TTL", "0"))     # حذف پیام بازخورد (ثانیه)؛ 0 یعنی پاک نشود
POINTS_PER_CORRECT = int(os.getenv("POINTS_PER_CORRECT", "15"))  # امتیاز هر جواب درست
LEVEL_STEP = int(os.getenv("LEVEL_STEP", "100"))                 # امتیاز لازم برای هر لول
AUTO_DEFAULT_MIN = 10                                  # فاصله‌ی سوال خودکار (دقیقه)

DIFF_LABELS = {
    "easy": "🟢 آسان",
    "medium": "🟡 متوسط",
    "hard": "🔴 سخت",
    "mix": "🎲 ترکیبی",
}
CAT_LABELS = {
    "player": "👤 بازیکن",
    "team": "🏟️ تیم",
    "trophy": "🏆 جام و رقابت‌ها",
}

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s: %(message)s"
)
logger = logging.getLogger("football_quiz_bot")

# ---------------------------------------------------------------- حافظه (موقتی)
rounds = {}                      # chat_id -> جزئیات مسابقه‌ی جاری
pending_diff = {}                # chat_id -> سطح انتخابی (بین دو مرحله منو)
chat_scores = defaultdict(dict)  # chat_id -> {user_id: {"name": ..., "points": ...}}
auto_jobs = {}                   # chat_id -> job سوال خودکار

# ---------------------------------------------------------------- ابزارها
FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa(text: object) -> str:
    """تبدیل ارقام انگلیسی به فارسی."""
    return str(text).translate(FA_DIGITS)


def level_of(points: int) -> int:
    """لول بر اساس امتیاز: هر LEVEL_STEP امتیاز یک لول (۱۰۰ → لول ۱، ۲۰۰ → لول ۲، ...)."""
    return points // LEVEL_STEP


def cancel_job(job) -> None:
    """لغو امن یک تایمر؛ اگر تایمر قبلاً اجرا شده باشد خطا نمی‌دهد."""
    if job is None:
        return
    try:
        job.schedule_removal()
    except Exception:
        pass  # تایمر قبلاً اجرا شده / دیگر وجود ندارد


def build_q(q: dict) -> dict:
    """گزینه‌ها را جابه‌جا می‌کند و ایندکس جواب صحیح را دوباره محاسبه می‌کند."""
    pairs = list(enumerate(q["options"]))
    random.shuffle(pairs)
    correct = next(i for i, (orig, _) in enumerate(pairs) if orig == q["correct"])
    return {
        "text": q["q"],
        "opts": [opt for _, opt in pairs],
        "correct": correct,
        "cat": q["cat"],
        "exp": q.get("exp", ""),
    }


def pick_questions(diff: str, n: int) -> list:
    if diff == "mix":
        pool = QUESTIONS["easy"] + QUESTIONS["medium"] + QUESTIONS["hard"]
    else:
        pool = QUESTIONS.get(diff, QUESTIONS["easy"])
    return [build_q(q) for q in random.sample(pool, min(n, len(pool)))]


def answer_kb(round_id: str, q_idx: int, opts: list) -> InlineKeyboardMarkup:
    kb = []
    for i in range(0, len(opts), 2):
        row = [
            InlineKeyboardButton(
                f"{fa(j + 1)}. {opts[j]}",
                callback_data=f"a|{round_id}|{q_idx}|{j}",
            )
            for j in range(i, min(i + 2, len(opts)))
        ]
        kb.append(row)
    return InlineKeyboardMarkup(kb)


def reveal_kb(q: dict) -> InlineKeyboardMarkup:
    kb = []
    for i, opt in enumerate(q["opts"]):
        mark = "✅" if i == q["correct"] else "❌"
        kb.append([InlineKeyboardButton(f"{mark} {opt}", callback_data="done")])
    return InlineKeyboardMarkup(kb)


def question_text(r: dict, idx: int) -> str:
    q = r["questions"][idx]
    cat = CAT_LABELS.get(q["cat"], "")
    return (
        f"⚽️ سوال {fa(idx + 1)} از {fa(r['total'])}\n"
        f"📊 سطح: {r['diff_label']}  {cat}\n"
        f"⏱ مهلت پاسخ: {fa(QUESTION_TIME)} ثانیه\n\n"
        f"❓ {q['text']}"
    )


def start_round(chat_id: int, diff_key: str, count: int, auto: bool = False) -> dict:
    rid = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    r = {
        "round_id": rid,
        "questions": pick_questions(diff_key, count),
        "q_idx": 0,
        "total": count,
        "diff_label": DIFF_LABELS[diff_key],
        "scores": {},       # user_id -> {"name": ..., "points": ...}
        "answered": set(),   # کسانی که به این سوال جواب داده‌اند
        "locked": False,     # سوال بسته شده؟ (بعد از اولین پاسخ یا اتمام مهلت)
        "msg_id": None,
        "auto": auto,
        "jobs": [],
    }
    rounds[chat_id] = r
    return r


def user_name(user) -> str:
    return user.full_name or user.username or "بازیکن ناشناس"


# ---------------------------------------------------------------- ارسال سوال
async def send_current_question(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    r = rounds[chat_id]
    q = r["questions"][r["q_idx"]]
    if context.job_queue is None:
        # این خطا یعنی وابستگی JobQueue نصب نشده؛ راه‌حل: pip install "python-telegram-bot[job-queue]"
        logger.error("JobQueue فعال نیست! تایمرها کار نمی‌کنند. پکیج [job-queue] را نصب کن.")
        await context.bot.send_message(
            chat_id, "⚠️ خطای داخلی: تایمر سوالات فعال نیست. لطفاً به ادمین خبر بده."
        )
        return
    # لغو تایمرهای قبلی این مسابقه تا تایمر تکراری اجرا نشود
    for job in r["jobs"]:
        cancel_job(job)
    r["jobs"] = []
    r["locked"] = False          # سوال جدید باز است
    r["answered"] = set()        # سوال جدید: همه می‌توانند دوباره جواب دهند
    msg = await context.bot.send_message(
        chat_id,
        question_text(r, r["q_idx"]),
        reply_markup=answer_kb(r["round_id"], r["q_idx"], q["opts"]),
    )
    r["msg_id"] = msg.message_id
    job = context.job_queue.run_once(
        on_timeout,
        QUESTION_TIME,
        data={"chat_id": chat_id, "round_id": r["round_id"], "q_idx": r["q_idx"]},
    )
    r["jobs"].append(job)


# ---------------------------------------------------------------- تایمرها
async def on_timeout(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    r = rounds.get(data["chat_id"])
    if not r or r["round_id"] != data["round_id"] or r["q_idx"] != data["q_idx"]:
        return
    r["locked"] = True  # مهلت تمام شد؛ دیگر پاسخی پذیرفته نمی‌شود
    q = r["questions"][data["q_idx"]]
    text = question_text(r, data["q_idx"])
    text += f"\n\n⏱ زمان تمام شد!\n✅ جواب صحیح: {q['opts'][q['correct']]}"
    if q.get("exp"):
        text += f"\n💡 {q['exp']}"
    try:
        await context.bot.edit_message_text(
            text,
            chat_id=data["chat_id"],
            message_id=r["msg_id"],
            reply_markup=reveal_kb(q),
        )
    except Exception as exc:
        logger.warning("ویرایش پیام سوال ناموفق بود: %s", exc)
    context.job_queue.run_once(
        advance,
        REVEAL_DELAY,
        data={"chat_id": data["chat_id"], "round_id": r["round_id"]},
    )


async def advance(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    r = rounds.get(data["chat_id"])
    if not r or r["round_id"] != data["round_id"]:
        return
    r["q_idx"] += 1
    if r["q_idx"] >= r["total"]:
        await finish_round(data["chat_id"], context)
        return
    try:
        await send_current_question(data["chat_id"], context)
    except Exception as exc:
        logger.error("نمایش سوال بعدی ناموفق بود: %s", exc)


async def delete_later(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    try:
        await context.bot.delete_message(data["chat_id"], data["msg_id"])
    except Exception:
        pass


# ---------------------------------------------------------------- پایان مسابقه
async def finish_round(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    r = rounds.pop(chat_id, None)
    if not r:
        return
    for job in r.get("jobs", []):
        cancel_job(job)
    if r["auto"]:
        return  # سوال خودکار: فقط نمایش جواب کافی است
    scores = sorted(r["scores"].items(), key=lambda kv: kv[1]["points"], reverse=True)
    if not scores:
        text = "🏁 مسابقه تمام شد!\n\n😴 کسی جوابی نداد! دفعه‌ی بعد حتماً شرکت کن."
    else:
        medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
        lines = [
            f"{medals[i]} {fa(i + 1)}. {v['name']} — {fa(v['points'])} امتیاز | لول {fa(level_of(v['points']))}"
            for i, (_, v) in enumerate(scores)
        ]
        text = "🏁 پایان مسابقه!\n\n" + "\n".join(lines) + "\n\n📊 جدول کلی گروه: /score"
    await context.bot.send_message(chat_id, text)


# ---------------------------------------------------------------- سوال خودکار
async def auto_ask(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.data["chat_id"]
    if chat_id in rounds:
        return  # مسابقه‌ی دستی در جریان است؛ رد شو
    diff = random.choice(["easy", "medium", "hard"])
    start_round(chat_id, diff, 1, auto=True)
    await send_current_question(chat_id, context)


# ---------------------------------------------------------------- دستورها
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "⚽️ سلام! من بات کوییز فوتبالم.\n\n"
        "🔸 من را به گروه اضافه کن و دستور /quiz را بفرست تا مسابقه شروع شود.\n"
        "🔸 سوالات چهارگزینه‌ای درباره‌ی بازیکن‌ها، تیم‌ها و جام‌های فوتبال، "
        "در سه سطح آسان، متوسط و سخت.\n"
        "💰 هر جواب درست ۱۵ امتیاز دارد و با هر ۱۰۰ امتیاز یک لول بالاتر می‌روی "
        "(لول ۱: ۱۰۰، لول ۲: ۲۰۰، لول ۳: ۳۰۰ و...).\n\n"
        "📌 دستورها:\n"
        "• /quiz — شروع مسابقه (انتخاب سطح و تعداد سوال)\n"
        "• /score — جدول امتیازهای گروه\n"
        "• /auto — سوال خودکار دوره‌ای (مثلاً /auto 5 یعنی هر ۵ دقیقه)\n"
        "• /autooff — توقف سوال خودکار\n"
        "• /cancel — لغو مسابقه‌ی جاری\n"
        "• /help — راهنما"
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat.id in rounds:
        await update.message.reply_text("⏳ الان یک مسابقه در جریان است! صبر کن یا /cancel بفرست.")
        return
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🟢 آسان", callback_data="d|easy"),
                InlineKeyboardButton("🟡 متوسط", callback_data="d|medium"),
            ],
            [
                InlineKeyboardButton("🔴 سخت", callback_data="d|hard"),
                InlineKeyboardButton("🎲 ترکیبی", callback_data="d|mix"),
            ],
            [InlineKeyboardButton("🚫 انصراف", callback_data="d|no")],
        ]
    )
    await update.message.reply_text("🎯 سطح سوالات را انتخاب کن:", reply_markup=kb)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    r = rounds.pop(chat.id, None)
    if not r:
        await update.message.reply_text("⚠️ مسابقه‌ای در جریان نیست.")
        return
    for job in r.get("jobs", []):
        cancel_job(job)
    await update.message.reply_text("🚫 مسابقه‌ی جاری لغو شد.")


async def cmd_score(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    scores = chat_scores.get(chat.id, {})
    if not scores:
        await update.message.reply_text("📊 هنوز امتیازی ثبت نشده! اولین مسابقه را با /quiz شروع کن.")
        return
    top = sorted(scores.items(), key=lambda kv: kv[1]["points"], reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"] + ["🔹"] * 7
    lines = [
        f"{medals[i]} {fa(i + 1)}. {v['name']} — {fa(v['points'])} امتیاز | لول {fa(level_of(v['points']))}"
        for i, (_, v) in enumerate(top)
    ]
    await update.message.reply_text("🏆 جدول امتیازهای گروه:\n\n" + "\n".join(lines))


async def cmd_auto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat.id in auto_jobs:
        await update.message.reply_text("🤖 حالت خودکار از قبل فعال است. برای توقف: /autooff")
        return
    minutes = AUTO_DEFAULT_MIN
    if context.args:
        try:
            minutes = max(1, int(context.args[0]))
        except ValueError:
            pass
    job = context.job_queue.run_repeating(
        auto_ask, interval=minutes * 60, first=10, data={"chat_id": chat.id}
    )
    auto_jobs[chat.id] = job
    await update.message.reply_text(
        f"🤖 حالت خودکار فعال شد: هر {fa(minutes)} دقیقه یک سوال می‌پرسم. (توقف با /autooff)"
    )


async def cmd_autooff(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    job = auto_jobs.pop(chat.id, None)
    if not job:
        await update.message.reply_text("🤖 حالت خودکار فعال نیست.")
        return
    job.schedule_removal()
    await update.message.reply_text("🤖 حالت سوال خودکار متوقف شد.")


# ---------------------------------------------------------------- دکمه‌ها
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data
    chat_id = query.message.chat.id

    # --- انتخاب سطح
    if data.startswith("d|"):
        await query.answer()
        diff = data.split("|")[1]
        if diff == "no":
            pending_diff.pop(chat_id, None)
            await query.edit_message_text("🚫 لغو شد.")
            return
        pending_diff[chat_id] = diff
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("۵ سوال", callback_data="c|5"),
                    InlineKeyboardButton("۱۰ سوال", callback_data="c|10"),
                ],
                [InlineKeyboardButton("🚫 انصراف", callback_data="c|no")],
            ]
        )
        await query.edit_message_text(
            f"🎯 سطح: {DIFF_LABELS[diff]}\n\nچند سوال بپرسم؟", reply_markup=kb
        )
        return

    # --- انتخاب تعداد
    if data.startswith("c|"):
        await query.answer()
        count = data.split("|")[1]
        if count == "no":
            pending_diff.pop(chat_id, None)
            await query.edit_message_text("🚫 لغو شد.")
            return
        diff = pending_diff.pop(chat_id, "mix")
        r = start_round(chat_id, diff, int(count))
        await query.edit_message_text(
            f"🏁 مسابقه شروع شد!\n"
            f"📊 سطح: {r['diff_label']} | تعداد: {fa(r['total'])} سوال\n\n"
            f"سوال اول می‌آید... ⚽️"
        )
        await send_current_question(chat_id, context)
        return

    # --- پاسخ به سوال
    if data.startswith("a|"):
        r = rounds.get(chat_id)
        if not r:
            await query.answer("⏳ این مسابقه تمام شده!")
            return
        try:
            _, rid, qidx_s, opt_s = data.split("|")
            qidx, opt = int(qidx_s), int(opt_s)
        except ValueError:
            await query.answer("⚠️ خطا در پاسخ.")
            return
        if rid != r["round_id"] or qidx != r["q_idx"] or r.get("locked"):
            await query.answer("🔒 این سوال بسته شده است!")
            return
        user = query.from_user
        if user.id in r["answered"]:
            await query.answer("قبلاً به این سوال جواب داده‌ای! 😉")
            return
        r["answered"].add(user.id)
        q = r["questions"][qidx]
        name = user_name(user)
        is_correct = opt == q["correct"]
        if is_correct:
            s = r["scores"].setdefault(user.id, {"name": name, "points": 0})
            s["points"] += POINTS_PER_CORRECT
            cs = chat_scores[chat_id].setdefault(user.id, {"name": name, "points": 0})
            old_level = level_of(cs["points"])
            cs["points"] += POINTS_PER_CORRECT
            cs["name"] = name
            new_level = level_of(cs["points"])
            text = (
                f"✅ {name} — درست بود! +{fa(POINTS_PER_CORRECT)} امتیاز\n"
                f"📊 مجموع: {fa(cs['points'])} امتیاز | لول {fa(new_level)}"
            )
            if new_level > old_level and new_level >= 1:
                await query.message.reply_text(
                    f"🎉 تبریک {name}! به لول {fa(new_level)} رسیدی! 🏆"
                )
        else:
            cs = chat_scores.get(chat_id, {}).get(user.id)
            pts = cs["points"] if cs else 0
            text = (
                f"❌ {name} — اشتباه بود.\n"
                f"جواب صحیح: {q['opts'][q['correct']]}\n"
                f"📊 امتیازت: {fa(pts)} | لول {fa(level_of(pts))}"
            )
        await query.answer("✅" if is_correct else "❌")
        # --- اولین پاسخ به این سوال: سوال می‌بندد و بلافاصله به سوال بعدی می‌رویم
        r["locked"] = True
        for job in r["jobs"]:
            cancel_job(job)
        r["jobs"] = []
        reveal_text = question_text(r, qidx)
        reveal_text += f"\n\n✅ جواب صحیح: {q['opts'][q['correct']]}"
        if q.get("exp"):
            reveal_text += f"\n💡 {q['exp']}"
        try:
            await query.message.edit_text(reveal_text, reply_markup=reveal_kb(q))
        except Exception as exc:
            logger.warning("ویرایش پیام سوال ناموفق بود: %s", exc)
        msg = await query.message.reply_text(text)
        if FEEDBACK_TTL > 0:
            context.job_queue.run_once(
                delete_later,
                FEEDBACK_TTL,
                data={"chat_id": chat_id, "msg_id": msg.message_id},
            )
        next_job = context.job_queue.run_once(
            advance,
            NEXT_AFTER_FIRST,
            data={"chat_id": chat_id, "round_id": r["round_id"]},
        )
        r["jobs"].append(next_job)
        return

    # --- دکمه‌های قفل‌شده بعد از پایان سوال
    await query.answer("🔒 این سوال به پایان رسیده است.")


# ---------------------------------------------------------------- خطاها
async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("خطای غیرمنتظره: %s", context.error, exc_info=context.error)


# ---------------------------------------------------------------- اجرا
async def post_init(app: Application) -> None:
    await app.bot.set_my_commands(
        [
            ("quiz", "شروع مسابقه کوییز فوتبال"),
            ("score", "جدول امتیازهای گروه"),
            ("auto", "سوال خودکار دوره‌ای (مثلاً /auto 5)"),
            ("autooff", "توقف سوال خودکار"),
            ("cancel", "لغو مسابقه‌ی جاری"),
            ("help", "راهنما"),
        ]
    )


def main() -> None:
    if not TOKEN:
        raise SystemExit("❌ متغیر محیطی BOT_TOKEN تنظیم نشده است!")
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("quiz", cmd_quiz))
    app.add_handler(CommandHandler("score", cmd_score))
    app.add_handler(CommandHandler("auto", cmd_auto))
    app.add_handler(CommandHandler("autooff", cmd_autooff))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_error_handler(on_error)
    logger.info("⚽️ ربات کوییز فوتبال در حال اجراست... (پرسش‌وپاسخ با پولینگ)")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
