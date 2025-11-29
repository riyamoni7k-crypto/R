import logging
import time
from datetime import datetime
from threading import Timer

# লাইব্রেরি ইমপোর্ট
import pyrebase
from telegram import Update
from telegram.ext import (
    Updater, CommandHandler, MessageHandler, Filters, CallbackContext
)
from apscheduler.schedulers.background import BackgroundScheduler

# --- ১. প্রাথমিক সেটআপ ও লগিং ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', 
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- ২. কনফিগারেশন ও Firebase সংযোগ ---
# !!! আপনার বট টোকেন ও চ্যাট আইডি সেট করা হয়েছে !!!
TOKEN = "8505899087:AAFIjzBb_kYsI2Ul1vvTt05FPlhgjEJC0tg" 
OWNER_CHAT_ID = 8000199508 # আপনার ব্যক্তিগত চ্যাট আইডি

# আপনার Firebase কনফিগারেশন
FIREBASE_CONFIG = {
    "apiKey": "AIzaSyBM6wstK1_wwo8iMVfLf7JrXPpMUaRccOU",
    "authDomain": "piyas123-c556b.firebaseapp.com",
    "databaseURL": "https://piyas123-c556b-default-rtdb.firebaseio.com",
    "projectId": "piyas123-c556b",
    "storageBucket": "piyas123-c556b.firebasestorage.app"
}

try:
    firebase = pyrebase.initialize_app(FIREBASE_CONFIG)
    db = firebase.database()
    logger.info("Firebase সংযোগ সফল হয়েছে।")
except Exception as e:
    logger.error(f"Firebase সংযোগ ব্যর্থ: {e}")
    db = None

# নিষিদ্ধ শব্দের তালিকা: Firebase থেকে লোড করা হবে (যদি না লোড হয়, ডিফল্ট ব্যবহার করা হবে)
BAD_WORDS = ["খারাপশব্দ", "স্প্যামলিংক", "অশালীন", "বাজে"]

def load_bad_words():
    """Firebase থেকে নিষিদ্ধ শব্দের তালিকা লোড করা।"""
    global BAD_WORDS
    if db:
        try:
            words = db.child("settings").child("bad_words").get().val()
            if words and isinstance(words, str):
                BAD_WORDS = [word.strip().lower() for word in words.split(',')]
                logger.info(f"Firebase থেকে নিষিদ্ধ শব্দ লোড হয়েছে: {BAD_WORDS}")
        except Exception as e:
            logger.error(f"Firebase থেকে শব্দ লোড করতে ব্যর্থ: {e}")
            
# শুরুতেই একবার লোড করা হলো
load_bad_words()


# APScheduler সেটআপ
scheduler = BackgroundScheduler(timezone="Asia/Dhaka") 
scheduler.start()

# --- ৩. রিমাইন্ডার ফাংশনালিটি ---

def save_reminder(user_id, run_datetime_str, text):
    """রিমাইন্ডার ডেটাবেসে সংরক্ষণ করা।"""
    if not db: return None
    data = {
        "user_id": user_id,
        "text": text,
        "run_time": run_datetime_str,
        "status": "pending",
        "created_at": time.time()
    }
    try:
        # push() ব্যবহার করে Firebase-এ একটি ইউনিক কী তৈরি করা
        return db.child("reminders").child(str(user_id)).push(data)['name']
    except Exception as e:
        logger.error(f"রিমাইন্ডার সেভ করতে ব্যর্থ: {e}")
        return None

def send_reminder_message(context: CallbackContext, chat_id: int, text: str, reminder_key: str):
    """শিডিউল অনুযায়ী মেসেজ পাঠানোর ফাংশন।"""
    try:
        context.bot.send_message(chat_id=chat_id, text=f"🔔 **টেলিকাস্টাল রিমাইন্ডার!**\nসময় হয়েছে: `{text}`", parse_mode='Markdown')
        
        # মেসেজ পাঠানোর পর ডেটাবেসে স্ট্যাটাস আপডেট করা
        if db and reminder_key:
            db.child("reminders").child(str(chat_id)).child(reminder_key).update({"status": "sent"})
            
    except Exception as e:
        logger.error(f"রিমাইন্ডার পাঠাতে ব্যর্থ: {e}")


def set_reminder(update: Update, context: CallbackContext) -> None:
    """/remind কমান্ড হ্যান্ডল করা।"""
    if not context.args or len(context.args) < 3:
        update.message.reply_text(
            "⚠️ ফরম্যাট ভুল!\nব্যবহার করুন: `/remind YYYY-MM-DD HH:MM [আপনার মেসেজ]`\n\n**উদাহরণ:** `/remind 2026-03-01 10:30 মিটিং আছে`",
            parse_mode='Markdown'
        )
        return

    try:
        date_str = context.args[0]
        time_str = context.args[1]
        datetime_str = f"{date_str} {time_str}"
        reminder_text = " ".join(context.args[2:])
        chat_id = update.effective_chat.id
        
        # ইউজার ইনপুটকে datetime অবজেক্টে রূপান্তর করা
        run_datetime = datetime.strptime(datetime_str, '%Y-%m-%d %H:%M')
        
        if run_datetime < datetime.now():
             update.message.reply_text("⛔️ অতীতে রিমাইন্ডার সেট করা যায় না। ভবিষ্যতের সময় দিন।")
             return

        # ১. ডেটাবেসে সংরক্ষণ
        reminder_key = save_reminder(chat_id, datetime_str, reminder_text) 

        if not reminder_key:
             update.message.reply_text("⛔️ দুঃখিত, ডেটাবেস সংযোগ না থাকার কারণে রিমাইন্ডার সেট করা গেল না।")
             return

        # ২. APScheduler-এ জব যোগ করা
        scheduler.add_job(
            send_reminder_message, 
            'date', 
            run_date=run_datetime, 
            args=[context, chat_id, reminder_text, reminder_key],
            id=reminder_key 
        )
        
        update.message.reply_text(
            f"✅ **রিমাইন্ডার সফলভাবে সেট করা হয়েছে!**\n"
            f"🗓️ সময়: {run_datetime.strftime('%d %B, %Y')} - {run_datetime.strftime('%I:%M %p')}\n"
            f"📝 বিষয়: {reminder_text}",
            parse_mode='Markdown'
        )

    except ValueError:
        update.message.reply_text("⛔️ তারিখ বা সময়ের ফরম্যাট সঠিক নয়। ব্যবহার করুন: `YYYY-MM-DD HH:MM`।")
    except Exception as e:
        logger.error(f"রিমাইন্ডার সেটিং ব্যর্থ: {e}")
        update.message.reply_text("⛔️ দুঃখিত, রিমাইন্ডার সেট করতে একটি অপ্রত্যাশিত সমস্যা হয়েছে।")

# --- ৪. স্প্যাম মডারেটর ফাংশনালিটি ---

def delete_and_log_spam(message, reason, context):
    """মেসেজ ডিলিট করা ও Firebase-এ লগ করা।"""
    try:
        message.delete()
        # স্প্যামারকে সতর্ক করা
        context.bot.send_message(
            chat_id=message.chat_id, 
            text=f"⚠️ {message.from_user.first_name}, **{reason}** ব্যবহারের জন্য মেসেজ মুছে ফেলা হয়েছে।",
            parse_mode='Markdown',
        )
        # Firebase-এ লগ করা
        if db:
            db.child("spam_logs").child(str(message.chat_id)).push({
                "user": message.from_user.id, 
                "reason": reason, 
                "timestamp": time.time()
            })
    except Exception as e:
        logger.error(f"মেসেজ ডিলিট করতে ব্যর্থ: {e}")

def anti_spam_check(update: Update, context: CallbackContext) -> None:
    """গ্রুপ মেসেজ চেক করে স্প্যাম হলে ডিলিট করা।"""
    message = update.effective_message
    
    # অ্যাডমিন বা মডারেটরদের মেসেজ ইগনোর করা
    if message.from_user.id == OWNER_CHAT_ID: # বট মালিকের আইডি
        return
    
    # ১. নিষিদ্ধ শব্দের চেক
    if message.text:
        text = message.text.lower()
        if any(word in text for word in BAD_WORDS):
            delete_and_log_spam(message, "নিষিদ্ধ শব্দ", context)
            return
                
    # ২. অতিরিক্ত লিংক/ফাইল সুরক্ষা চেক 
    if message.entities:
        for entity in message.entities:
            if entity.type in ['url', 'text_link']:
                delete_and_log_spam(message, "অযাচিত লিংক", context)
                return

# --- ৫. অন্যান্য কমান্ড ও স্টার্ট ফাংশন ---

def start_command(update: Update, context: CallbackContext) -> None:
    """/start কমান্ড হ্যান্ডল করা।"""
    update.message.reply_text(
        "👋 স্বাগতম! আমি **টেলিকাস্টাল** বট, আপনার গ্রুপের প্রহরী ও ব্যক্তিগত সংগঠক।\n\n"
        "🛡️ **নিরাপত্তা:** গ্রুপে স্প্যাম ও খারাপ কনটেন্ট স্বয়ংক্রিয়ভাবে মুছে ফেলি।\n"
        "📅 **সংগঠন:** রিমাইন্ডার সেট করতে ব্যবহার করুন: `/remind YYYY-MM-DD HH:MM [মেসেজ]`\n\n"
        "আরো জানতে: `/help`",
        parse_mode='Markdown'
    )

def help_command(update: Update, context: CallbackContext) -> None:
    """/help কমান্ড হ্যান্ডল করা।"""
    update.message.reply_text(
        "📜 **টেলিকাস্টাল সাহায্য (Help)**\n\n"
        "**📅 রিমাইন্ডার কমান্ড (ব্যক্তিগত বা গ্রুপ):**\n"
        "`/remind YYYY-MM-DD HH:MM [মেসেজ]`\n"
        "**উদাহরণ:** `/remind 2026-03-01 10:30 রিপোর্ট জমা`\n\n"
        "**🛡️ মডারেটর ফিচার:**\n"
        "আমি স্বয়ংক্রিয়ভাবে নিষিদ্ধ শব্দ ও অযাচিত লিংক মুছে দিই।\n\n"
        "**⚙️ Firebase নিয়ন্ত্রণ:**\n"
        "Firebase Realtime Database-এর `settings/bad_words` নোডে কমা (,) দিয়ে শব্দ লিখে আপনি Forbidden Word List পরিবর্তন করতে পারেন।",
        parse_mode='Markdown'
    )

def main():
    """বট চালু করা।"""
    updater = Updater(TOKEN)
    dispatcher = updater.dispatcher

    # কমান্ড হ্যান্ডলার
    dispatcher.add_handler(CommandHandler("start", start_command))
    dispatcher.add_handler(CommandHandler("help", help_command))
    dispatcher.add_handler(CommandHandler("remind", set_reminder))

    # মেসেজ হ্যান্ডলার (স্প্যাম চেক)
    dispatcher.add_handler(MessageHandler(Filters.text & (Filters.group | Filters.private), anti_spam_check))

    # বট শুরু
    updater.start_polling()
    updater.idle()

if __name__ == '__main__':
    logger.info("TeleCastle Bot চালু হচ্ছে...")
    main()